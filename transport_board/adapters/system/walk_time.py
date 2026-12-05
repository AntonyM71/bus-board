"""Walking time between two points, from the FOSSGIS OSRM server (OpenStreetMap data).

Free, no key. The answer is cached in a file keyed by both coordinates, so the
server is only asked when home or a stop changes.
"""
from __future__ import annotations

import json
import math
import sys
import urllib.request
from pathlib import Path

URL = "https://routing.openstreetmap.de/routed-foot/route/v1/foot/{},{};{},{}?overview=false"


def _route_seconds(a: list[float], b: list[float]) -> float:
    url = URL.format(a[1], a[0], b[1], b[0])  # config is lat,lon; OSRM wants lon,lat
    request = urllib.request.Request(url, headers={"User-Agent": "transport-board"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)["routes"][0]["duration"]


def walk_minutes(home: list[float], dest: list[float], cache_file: Path, fetch=_route_seconds) -> int | None:
    """Minutes rounded up, or None if it is not cached and the lookup failed."""
    key = f"{home[0]},{home[1]}->{dest[0]},{dest[1]}"
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    if key not in cache:
        try:
            # ponytail: trusts OSRM's walking pace (about 5 km/h). If it runs
            # optimistic for this household, raise buffer_minutes.
            cache[key] = math.ceil(fetch(home, dest) / 60)
        except Exception as e:
            print(f"walk time lookup failed: {e}", file=sys.stderr)
            return None
        cache_file.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    return cache[key]
