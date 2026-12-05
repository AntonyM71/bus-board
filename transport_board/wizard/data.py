"""Network lookups for the setup wizard (standard library only)."""
import csv
import io
import json
import math
import re
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from transport_board.adapters.sources.bus_bods.timetable import DAYS_AHEAD, running_services

REGIONS = {
    "north_east": "North East",
    "north_west": "North West",
    "yorkshire": "Yorkshire and the Humber",
    "east_midlands": "East Midlands",
    "west_midlands": "West Midlands",
    "east_anglia": "East of England",
    "south_east": "South East",
    "south_west": "South West",
    "london": "London",
}
_BY_LABEL = {label.lower(): name for name, label in REGIONS.items()}
_BY_LABEL["greater london"] = "london"

NOMINATIM = "https://nominatim.openstreetmap.org/search"


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float
    region: str | None


def _get_json(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "transport-board"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def region_for(state_district: str | None) -> str | None:
    return _BY_LABEL.get((state_district or "").lower())


def geocode(query: str, fetch_json=_get_json) -> list[Place]:
    params = urllib.parse.urlencode({
        "q": query, "format": "json", "addressdetails": 1, "limit": 5, "countrycodes": "gb",
    })
    return [
        Place(r["display_name"], float(r["lat"]), float(r["lon"]),
              region_for(r["address"].get("state_district")))
        for r in fetch_json(f"{NOMINATIM}?{params}")
        if r.get("address", {}).get("state") == "England"
    ]


@dataclass(frozen=True)
class NearbyStop:
    stop_id: str
    name: str
    lat: float
    lon: float
    distance_m: int
    services: tuple[str, ...]
    headsigns: tuple[str, ...]


def nearby_stops(gtfs_zip: Path, lat: float, lon: float, radius_m: int, today: date,
                 limit: int = 8) -> list[NearbyStop]:
    """Stops within radius_m of (lat, lon) that a bus boards at in the next week, nearest first."""
    # ponytail: flat-earth metres, as bus_bods/live.py; fine over a few kilometres.
    kx = math.cos(math.radians(lat)) * 111320
    with zipfile.ZipFile(gtfs_zip) as z:

        def rows(name):
            return csv.DictReader(io.TextIOWrapper(z.open(name), encoding="utf-8-sig"))

        near = {}  # stop_id -> (distance_m, row)
        for r in rows("stops.txt"):
            d = math.hypot((float(r["stop_lon"]) - lon) * kx, (float(r["stop_lat"]) - lat) * 110540)
            if d <= radius_m:
                near[r["stop_id"]] = (d, r)
        if not near:
            return []

        pattern = re.compile(b"|".join(re.escape(s.encode()) for s in near))
        boards = {}  # trip_id -> stop_ids it picks up at
        with z.open("stop_times.txt") as f:
            header = next(csv.reader([f.readline().decode("utf-8-sig")]))
            for line in f:
                if pattern.search(line):
                    r = dict(zip(header, next(csv.reader([line.decode("utf-8")]))))
                    if r["stop_id"] in near and r.get("pickup_type") != "1":
                        boards.setdefault(r["trip_id"], set()).add(r["stop_id"])

        days = [today + timedelta(days=n) for n in range(DAYS_AHEAD + 1)]
        running = running_services(rows("calendar.txt"), rows("calendar_dates.txt"), days)
        routes = {r["route_id"]: r["route_short_name"] or r["route_long_name"] for r in rows("routes.txt")}
        services, headsigns = {}, {}
        for r in rows("trips.txt"):
            if r["trip_id"] in boards and running[r["service_id"]]:
                for stop_id in boards[r["trip_id"]]:
                    services.setdefault(stop_id, set()).add(routes[r["route_id"]])
                    if r.get("trip_headsign"):
                        headsigns.setdefault(stop_id, set()).add(r["trip_headsign"])

    return [
        NearbyStop(stop_id, r["stop_name"], float(r["stop_lat"]), float(r["stop_lon"]), round(d),
                   tuple(sorted(services[stop_id])), tuple(sorted(headsigns.get(stop_id, ()))))
        for stop_id, (d, r) in sorted(near.items(), key=lambda kv: kv[1][0])
        if stop_id in services
    ][:limit]


@dataclass(frozen=True)
class Destination:
    headsign: str
    services: tuple[str, ...]
    per_day: int  # most calls with this headsign on any single date in the cache


def destinations(cache: dict) -> list[Destination]:
    """Headsigns in the timetable, busiest first."""
    services: dict[str, set[str]] = {}
    days: dict[str, Counter] = {}
    for call in cache["calls"]:
        head = call["destination"]
        services.setdefault(head, set()).add(call["service"])
        days.setdefault(head, Counter()).update(call["dates"])
    found = [Destination(h, tuple(sorted(services[h])), max(days[h].values(), default=0)) for h in services]
    return sorted(found, key=lambda d: (-d.per_day, d.headsign))


def destination_stops(cache: dict, picked: set[str]) -> tuple[list[str], bool]:
    """Stop ids that tell the picked headsigns apart from the rest; warn if a final stop had to stand in."""
    mine = [c for c in cache["calls"] if c["destination"] in picked]
    others = {s for c in cache["calls"] if c["destination"] not in picked for s in c["calls_at"]}
    candidates = {s for c in mine for s in c["calls_at"]} - others
    chosen: set[str] = set()
    uncovered = mine
    while True:
        best = max(sorted(candidates), key=lambda s: sum(s in c["calls_at"] for c in uncovered), default=None)
        if best is None or not any(best in c["calls_at"] for c in uncovered):
            break
        chosen.add(best)
        uncovered = [c for c in uncovered if best not in c["calls_at"]]
    for call in uncovered:
        if call["calls_at"]:
            chosen.add(call["calls_at"][-1])
    return sorted(chosen), bool(uncovered)
