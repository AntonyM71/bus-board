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
import threading
import urllib.request
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path

from transport_board.core.domain import Departure, Mode
from transport_board.core.ports import Clock, SourceError

from .live import LATE_GRACE, LiveTracker, fetch_siri
from .timetable import CACHE_VERSION, DAYS_AHEAD, build_cache, hms

URL = "https://data.bus-data.dft.gov.uk/timetable/download/gtfs-file/{}/"
REFRESH_AFTER = timedelta(hours=24)
RETRY_AFTER = timedelta(minutes=30)
HORIZON = timedelta(hours=3)  # how far ahead get_departures looks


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


class BodsSource:
    def __init__(self, clock: Clock, region: str, data_dir: Path, download=_download, names: dict | None = None,
                 api_key: str | None = None, fetch_live=fetch_siri, live_lead: timedelta = timedelta(minutes=20)):
        self._names = names or {}  # timetable route code -> the name on the side of the bus
        self._clock = clock
        self._region = region
        self._dir = Path(data_dir)
        self._download = download
        self._caches: dict[str, dict] = {}
        self._errors: dict[str, str] = {}
        self._last_attempt: dict[str, datetime] = {}
        self._threads: dict[str, threading.Thread] = {}
        # Live data, only with an API key.
        self._tracker = LiveTracker(fetch_live, api_key, live_lead) if api_key else None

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
                    scheduled = start + hms(c["time"])
                    if now - LATE_GRACE <= scheduled <= now + HORIZON:
                        upcoming.append((c, scheduled, start))

        live = self._tracker is not None and not outdated
        expected = self._tracker.expected(upcoming, now) if live else [None] * len(upcoming)
        return [
            Departure(Mode.BUS, c["operator"], self._names.get(c["service"], c["service"]), c["destination"],
                      frozenset(c["calls_at"]), scheduled, when)
            for (c, scheduled, _), when in zip(upcoming, expected)
        ]
