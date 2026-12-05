"""Bus departures from the Bus Open Data Service (BODS) timetable. Scheduled times only.

BODS publishes each region's timetable as one large GTFS zip (East Midlands is
about 150 MB). Once a day a background thread downloads it, keeps the rows for
one stop and the next week, and writes them to a small JSON cache. Polls read
the cache, so the board never waits on the download.

Stage 2 (not built): live lateness from the BODS vehicle-position feed.
"""
from __future__ import annotations

import csv
import io
import json
import os
import threading
import urllib.request
import zipfile
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

from transport_board.core.domain import Departure, Mode
from transport_board.core.ports import Clock, SourceError

URL = "https://data.bus-data.dft.gov.uk/timetable/download/gtfs-file/{}/"
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAYS_AHEAD = 7  # how long a cache stays usable if downloads keep failing
REFRESH_AFTER = timedelta(hours=24)
RETRY_AFTER = timedelta(minutes=30)
HORIZON = timedelta(hours=3)  # how far ahead get_departures looks


def _download(region: str, dest: Path) -> None:
    request = urllib.request.Request(URL.format(region), headers={"User-Agent": "transport-board"})
    with urllib.request.urlopen(request, timeout=60) as response, open(dest, "wb") as out:
        while chunk := response.read(1 << 20):
            out.write(chunk)


def build_cache(gtfs_zip: Path, stop_id: str, today: date) -> dict:
    """Extract one stop's calls for yesterday through DAYS_AHEAD from a GTFS zip."""
    with zipfile.ZipFile(gtfs_zip) as z:

        def rows(name):
            return csv.DictReader(io.TextIOWrapper(z.open(name), encoding="utf-8-sig"))

        def stop_times(keep):
            """Rows of stop_times.txt whose raw line passes `keep`, without parsing the rest."""
            with z.open("stop_times.txt") as f:
                header = next(csv.reader([f.readline().decode("utf-8-sig")]))
                if header[0] != "trip_id":
                    raise SourceError("unexpected stop_times.txt layout")
                for line in f:
                    if keep(line):
                        yield dict(zip(header, next(csv.reader([line.decode("utf-8")]))))

        # Pass 1: trips that pick up at this stop.
        needle = stop_id.encode()
        at_stop = {}  # trip_id -> (departure_time, stop_sequence)
        for r in stop_times(lambda line: needle in line):
            if r["stop_id"] == stop_id and r.get("pickup_type") != "1":
                at_stop[r["trip_id"]] = (r["departure_time"], int(r["stop_sequence"]))
        if not at_stop:
            raise SourceError(f"stop {stop_id} has no departures in the timetable")

        # Pass 2: where those trips call afterwards, for the destination filter.
        wanted = {t.encode() for t in at_stop}
        later_stops = defaultdict(list)
        for r in stop_times(lambda line: line.split(b",", 1)[0] in wanted):
            if int(r["stop_sequence"]) > at_stop[r["trip_id"]][1]:
                later_stops[r["trip_id"]].append(r["stop_id"])

        days = [today + timedelta(days=n) for n in range(-1, DAYS_AHEAD + 1)]
        ymds = {d.strftime("%Y%m%d"): d for d in days}
        running = defaultdict(set)  # service_id -> dates it runs
        for r in rows("calendar.txt"):
            for ymd, d in ymds.items():
                if r[WEEKDAYS[d.weekday()]] == "1" and r["start_date"] <= ymd <= r["end_date"]:
                    running[r["service_id"]].add(ymd)
        for r in rows("calendar_dates.txt"):
            if r["date"] in ymds:
                change = running[r["service_id"]].add if r["exception_type"] == "1" else running[r["service_id"]].discard
                change(r["date"])

        agencies = {r["agency_id"]: r["agency_name"] for r in rows("agency.txt")}
        routes = {r["route_id"]: r for r in rows("routes.txt")}
        calls = []
        for r in rows("trips.txt"):
            if r["trip_id"] in at_stop and running[r["service_id"]]:
                route = routes[r["route_id"]]
                calls.append({
                    "time": at_stop[r["trip_id"]][0],
                    "dates": sorted(running[r["service_id"]]),
                    "operator": agencies.get(route["agency_id"], ""),
                    "service": route["route_long_name"] or route["route_short_name"],
                    "destination": r.get("trip_headsign") or "",
                    "calls_at": later_stops[r["trip_id"]],
                })
    return {"built": today.isoformat(), "stop": stop_id, "calls": calls}


class BodsTimetableSource:
    def __init__(self, clock: Clock, region: str, data_dir: Path, download=_download, names: dict | None = None):
        self._names = names or {}  # timetable route code -> the name on the side of the bus
        self._clock = clock
        self._region = region
        self._dir = Path(data_dir)
        self._download = download
        self._caches: dict[str, dict] = {}
        self._errors: dict[str, str] = {}
        self._last_attempt: dict[str, datetime] = {}
        self._threads: dict[str, threading.Thread] = {}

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

        thread = self._threads.get(origin)
        busy = thread is not None and thread.is_alive()
        retry_due = origin not in self._last_attempt or now - self._last_attempt[origin] >= RETRY_AFTER
        if (cache is None or age >= REFRESH_AFTER) and not busy and retry_due:
            self._last_attempt[origin] = now
            self._threads[origin] = threading.Thread(target=self._refresh, args=(origin, now.date()), daemon=True)
            self._threads[origin].start()
            busy = True

        if cache is None:
            raise SourceError("downloading timetable" if busy else self._errors.get(origin, "no timetable"))
        if age > timedelta(days=DAYS_AHEAD):
            raise SourceError(self._errors.get(origin, "timetable cache expired"))

        out = []
        for day in (now.date() - timedelta(days=1), now.date()):  # yesterday: its after-midnight trips
            ymd = day.strftime("%Y%m%d")
            # GTFS times count from "noon minus 12h" and can pass 24:00:00.
            # ponytail: uses the clock's current UTC offset, so times on the far
            # side of a clock change are an hour out until the change happens.
            # Switch to ZoneInfo("Europe/London") (needs tzdata on Windows) if that matters.
            start = datetime.combine(day, time(12), now.tzinfo) - timedelta(hours=12)
            for c in cache["calls"]:
                if ymd in c["dates"]:
                    h, m, s = map(int, c["time"].split(":"))
                    scheduled = start + timedelta(hours=h, minutes=m, seconds=s)
                    if now <= scheduled <= now + HORIZON:
                        service = self._names.get(c["service"], c["service"])
                        out.append(Departure(Mode.BUS, c["operator"], service, c["destination"],
                                             frozenset(c["calls_at"]), scheduled))
        return out
