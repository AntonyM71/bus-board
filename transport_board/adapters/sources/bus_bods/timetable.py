"""Extract one stop's calls from a BODS regional GTFS timetable into a small cache."""
from __future__ import annotations

import csv
import io
import zipfile
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from transport_board.core.ports import SourceError

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAYS_AHEAD = 7  # how long a cache stays usable if downloads keep failing
PATH_MINUTES = 45  # how far back from the stop a trip's path reaches
CACHE_VERSION = 3  # 3: path stops carry their waiting time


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

        # Pass 2: every call of those trips: origin, path to this stop, and where they go next.
        wanted = {t.encode() for t in at_stop}
        trip_calls = defaultdict(list)  # trip_id -> [(stop_sequence, stop_id, departure_time, wait_seconds)]
        for r in stop_times(lambda line: line.split(b",", 1)[0] in wanted):
            # Timetabled waiting at a stop: time a late bus can make up.
            wait = max(0, _seconds(r["departure_time"]) - _seconds(r["arrival_time"] or r["departure_time"]))
            trip_calls[r["trip_id"]].append((int(r["stop_sequence"]), r["stop_id"], r["departure_time"], wait))

        shape = {}  # trip_id -> fields derived from its calls
        for trip, trip_stops in trip_calls.items():
            trip_stops.sort()
            our_time, our_seq = at_stop[trip]
            earliest = _seconds(our_time) - PATH_MINUTES * 60
            before = [c for c in trip_stops if c[0] < our_seq and _seconds(c[2]) >= earliest]
            ours = [c for c in trip_stops if c[0] == our_seq]
            after = [c for c in trip_stops if c[0] > our_seq]
            shape[trip] = {
                "origin": trip_stops[0][1],
                "origin_time": trip_stops[0][2],
                "path": before + ours + after[:1],
                "at": len(before),
                "calls_at": [c[1] for c in after],
            }
        path_stops = {c[1] for s in shape.values() for c in s["path"]}
        coords = {r["stop_id"]: (float(r["stop_lat"]), float(r["stop_lon"]))
                  for r in rows("stops.txt") if r["stop_id"] in path_stops}

        days = [today + timedelta(days=n) for n in range(-1, DAYS_AHEAD + 1)]
        running = running_services(rows("calendar.txt"), rows("calendar_dates.txt"), days)

        agencies = {r["agency_id"]: r for r in rows("agency.txt")}
        routes = {r["route_id"]: r for r in rows("routes.txt")}
        calls = []
        for r in rows("trips.txt"):
            if r["trip_id"] in at_stop and running[r["service_id"]]:
                route = routes[r["route_id"]]
                agency = agencies.get(route["agency_id"], {})
                s = shape[r["trip_id"]]
                if stop_id not in coords:  # no position for our own stop: nothing to measure against
                    s = s | {"path": [], "at": 0}
                calls.append({
                    "time": at_stop[r["trip_id"]][0],
                    "dates": sorted(running[r["service_id"]]),
                    "operator": agency.get("agency_name", ""),
                    "noc": agency.get("agency_noc", ""),
                    "service": route["route_long_name"] or route["route_short_name"],
                    "destination": r.get("trip_headsign") or "",
                    "calls_at": s["calls_at"],
                    "origin": s["origin"],
                    "origin_time": s["origin_time"],
                    # ponytail: a path stop missing from stops.txt is left out of the path,
                    # which only weakens the position match for that trip.
                    "path": [[*coords[c[1]], c[2], c[3]] for c in s["path"] if c[1] in coords],
                    "at": sum(1 for c in s["path"][:s["at"]] if c[1] in coords),
                })
    return {"version": CACHE_VERSION, "built": today.isoformat(), "stop": stop_id, "calls": calls}


def running_services(calendar_rows, calendar_date_rows, days: list[date]) -> dict[str, set[str]]:
    """service_id -> the YYYYMMDD dates among `days` it runs."""
    ymds = {d.strftime("%Y%m%d"): d for d in days}
    running = defaultdict(set)
    for r in calendar_rows:
        for ymd, d in ymds.items():
            if r[WEEKDAYS[d.weekday()]] == "1" and r["start_date"] <= ymd <= r["end_date"]:
                running[r["service_id"]].add(ymd)
    for r in calendar_date_rows:
        if r["date"] in ymds:
            change = running[r["service_id"]].add if r["exception_type"] == "1" else running[r["service_id"]].discard
            change(r["date"])
    return running


def _seconds(hms: str) -> int:
    h, m, s = map(int, hms.split(":"))
    return h * 3600 + m * 60 + s


def hms(text: str) -> timedelta:
    """A GTFS "HH:MM:SS" (hours can pass 24) as a timedelta."""
    return timedelta(seconds=_seconds(text))
