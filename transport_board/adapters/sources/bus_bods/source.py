"""Bus departures from the Bus Open Data Service (BODS): timetable, plus live times where a bus can be placed.

BODS publishes each region's timetable as one large GTFS zip (East Midlands is
about 200 MB). Once a day a background thread downloads it, keeps the rows for
one stop and the next week, and writes them to a small JSON cache. Polls read
the cache, so the board never waits on the download.

Live times come from BODS vehicle positions (SIRI-VM), fetched only while a bus
is close to its leave-by time or already being followed, at most once a minute.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import urllib.request
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path

from transport_board.core.domain import Departure, Mode
from transport_board.core.ports import Clock, SourceError

from .live import expected_at_stop, parse_siri_vm
from .timetable import CACHE_VERSION, DAYS_AHEAD, build_cache

URL = "https://data.bus-data.dft.gov.uk/timetable/download/gtfs-file/{}/"
LIVE_URL = "https://data.bus-data.dft.gov.uk/api/v1/datafeed/?boundingBox={},{},{},{}&api_key={}"
REFRESH_AFTER = timedelta(hours=24)
RETRY_AFTER = timedelta(minutes=30)
HORIZON = timedelta(hours=3)  # how far ahead get_departures looks
LATE_GRACE = timedelta(minutes=30)  # a late bus can still be coming after its scheduled time
MAX_REPORT_AGE = timedelta(minutes=5)
LIVE_MIN_INTERVAL = timedelta(seconds=60)
LIVE_BACKOFF_MAX = timedelta(minutes=15)
BBOX_MARGIN = 0.01  # degrees, about 1 km
UPSTREAM_SLACK = timedelta(minutes=5)  # extra route covered, for buses running late


def _download(region: str, dest: Path, progress: Callable[[int, int | None], None] | None = None) -> None:
    request = urllib.request.Request(URL.format(region), headers={"User-Agent": "transport-board"})
    with urllib.request.urlopen(request, timeout=60) as response, open(dest, "wb") as out:
        total = response.headers.get("Content-Length")
        done = 0
        while chunk := response.read(1 << 20):
            out.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, int(total) if total else None)


def _fetch_siri(bbox: tuple[float, float, float, float], api_key: str) -> bytes:
    request = urllib.request.Request(LIVE_URL.format(*bbox, api_key), headers={"User-Agent": "transport-board"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read()


class BodsSource:
    def __init__(self, clock: Clock, region: str, data_dir: Path, download=_download, names: dict | None = None,
                 api_key: str | None = None, fetch_live=_fetch_siri, live_lead: timedelta = timedelta(minutes=20)):
        self._names = names or {}  # timetable route code -> the name on the side of the bus
        self._clock = clock
        self._region = region
        self._dir = Path(data_dir)
        self._download = download
        self._caches: dict[str, dict] = {}
        self._errors: dict[str, str] = {}
        self._last_attempt: dict[str, datetime] = {}
        self._threads: dict[str, threading.Thread] = {}
        # Live data.
        self._api_key = api_key
        self._fetch_live = fetch_live
        self._live_lead = live_lead  # walk + buffer + live window, from config
        self._reports = []  # the last parsed vehicle reports
        self._last_fetch: datetime | None = None
        self._next_try: datetime | None = None  # set while backing off after a failure
        self._backoff = timedelta(0)
        self._live_status: str | None = None
        self._estimates: dict[tuple, datetime] = {}  # (noc, origin departure) -> last expected time

    def _file(self, origin: str) -> Path:
        return self._dir / f"timetable_{origin}.json"

    def _refresh(self, origin: str, today: date) -> None:
        gtfs = self._dir / f"timetable_{origin}.zip.part"
        try:
            self._download(self._region, gtfs)
            cache = build_cache(gtfs, origin, today)
            tmp = self._file(origin).with_suffix(".tmp")
            tmp.write_text(json.dumps(cache), encoding="utf-8")
            os.replace(tmp, self._file(origin))
            self._caches[origin] = cache
            self._errors.pop(origin, None)
        except Exception as e:
            self._errors[origin] = f"timetable download failed: {e}"
        finally:
            gtfs.unlink(missing_ok=True)

    def get_departures(self, origin: str) -> list[Departure]:
        now = self._clock.now()
        if origin not in self._caches:
            try:
                self._caches[origin] = json.loads(self._file(origin).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        cache = self._caches.get(origin)
        age = now.date() - date.fromisoformat(cache["built"]) if cache else None
        # An older cache format is still served, timetable-only, while a new one builds.
        outdated = cache is not None and cache.get("version") != CACHE_VERSION

        thread = self._threads.get(origin)
        busy = thread is not None and thread.is_alive()
        retry_due = origin not in self._last_attempt or now - self._last_attempt[origin] >= RETRY_AFTER
        if (cache is None or outdated or age >= REFRESH_AFTER) and not busy and retry_due:
            self._last_attempt[origin] = now
            self._threads[origin] = threading.Thread(target=self._refresh, args=(origin, now.date()), daemon=True)
            self._threads[origin].start()
            busy = True

        if cache is None:
            raise SourceError("downloading timetable" if busy else self._errors.get(origin, "no timetable"))
        if age > timedelta(days=DAYS_AHEAD):
            raise SourceError(self._errors.get(origin, "timetable cache expired"))

        upcoming = []  # (call, scheduled, start of its service day)
        for day in (now.date() - timedelta(days=1), now.date()):  # yesterday: its after-midnight trips
            ymd = day.strftime("%Y%m%d")
            # GTFS times count from "noon minus 12h" and can pass 24:00:00.
            # ponytail: uses the clock's current UTC offset, so times on the far
            # side of a clock change are an hour out until the change happens.
            # Switch to ZoneInfo("Europe/London") (needs tzdata on Windows) if that matters.
            start = datetime.combine(day, time(12), now.tzinfo) - timedelta(hours=12)
            for c in cache["calls"]:
                if ymd in c["dates"]:
                    scheduled = start + _hms(c["time"])
                    if now - LATE_GRACE <= scheduled <= now + HORIZON:
                        upcoming.append((c, scheduled, start))

        expected = self._live(cache, upcoming, now) if not outdated else {}
        return [
            Departure(Mode.BUS, c["operator"], self._names.get(c["service"], c["service"]), c["destination"],
                      frozenset(c["calls_at"]), scheduled, expected.get((id(c), start)))
            for c, scheduled, start in upcoming
        ]

    def _live(self, cache: dict, upcoming: list, now: datetime) -> dict[tuple, datetime]:
        """Expected times by (id(call), service day start), for the calls a live bus can be matched to."""
        if not self._api_key:
            return {}
        # Last estimate per journey, kept a while after it passes so a departed bus stays departed.
        self._estimates = {k: t for k, t in self._estimates.items() if t > now - LATE_GRACE}

        # Calls keyed the way the live feed describes a journey; a shared key is ambiguous, so dropped.
        by_key: dict[tuple, tuple | None] = {}
        for c, scheduled, start in upcoming:
            if c.get("path"):
                key = (c["noc"], start + _hms(c["origin_time"]))
                by_key[key] = None if key in by_key else (c, scheduled, start)

        # Only buses near their leave-by time, or already being followed, are worth a request.
        needed = [m for key, m in by_key.items() if m is not None and (
            now <= m[1] <= now + self._live_lead or self._estimates.get(key, now) > now)]
        due = self._last_fetch is None or now - self._last_fetch >= LIVE_MIN_INTERVAL
        if needed and due and (self._next_try is None or now >= self._next_try):
            self._last_fetch = now
            try:
                self._reports = parse_siri_vm(self._fetch_live(_bbox(needed, self._live_lead + UPSTREAM_SLACK), self._api_key))
                self._backoff, self._next_try = timedelta(0), None
                self._status("bus live data ok")
            except Exception as e:
                self._backoff = min(max(self._backoff * 2, timedelta(minutes=1)), LIVE_BACKOFF_MAX)
                self._next_try = now + self._backoff
                reason = (str(e) or type(e).__name__).replace(self._api_key, "***")
                self._status(f"bus live data unavailable: {reason}")

        # Reports that could be one of our journeys: same operator and start time, and the
        # same first stop when the report gives one.
        candidates = [
            r for r in self._reports
            if r.origin_aimed and now - r.recorded_at <= MAX_REPORT_AGE
            and by_key.get((r.noc, r.origin_aimed)) is not None
            and (not r.origin_ref or r.origin_ref == by_key[(r.noc, r.origin_aimed)][0]["origin"])
        ]
        reporting = Counter((r.noc, r.origin_aimed) for r in candidates)
        expected = {}
        for r in candidates:
            key = (r.noc, r.origin_aimed)
            if reporting[key] > 1:  # two buses claiming one journey: trust neither
                continue
            c, _, start = by_key[key]
            path = [(lat, lon, start + _hms(t), timedelta(seconds=w)) for lat, lon, t, w in c["path"]]
            when = expected_at_stop(path, c["at"], r.lat, r.lon, r.recorded_at)
            if when is not None:
                expected[(id(c), start)] = self._estimates[key] = when
        for key, m in by_key.items():
            # A bus seen passing the stop stays gone even once it has left the path.
            if m is not None and (id(m[0]), m[2]) not in expected and self._estimates.get(key, now) < now:
                expected[(id(m[0]), m[2])] = self._estimates[key]
        return expected

    def _status(self, message: str) -> None:
        if message != self._live_status:
            print(message, file=sys.stderr, flush=True)
            self._live_status = message


def _hms(hms: str) -> timedelta:
    h, m, s = map(int, hms.split(":"))
    return timedelta(hours=h, minutes=m, seconds=s)


def _bbox(needed: list, reach: timedelta) -> tuple[float, float, float, float]:
    """(min_lon, min_lat, max_lon, max_lat) around the last `reach` of route before the stop.

    Only that stretch matters: a bus further upstream isn't due before its leave-by
    window, and gets picked up as it comes closer.
    """
    points = []
    for c, _, _ in needed:
        stop = _hms(c["path"][c["at"]][2])
        points += [(lat, lon) for lat, lon, t, _ in c["path"] if stop - _hms(t) <= reach]
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    return (min(lons) - BBOX_MARGIN, min(lats) - BBOX_MARGIN, max(lons) + BBOX_MARGIN, max(lats) + BBOX_MARGIN)
