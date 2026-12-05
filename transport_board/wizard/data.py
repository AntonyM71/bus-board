"""Network lookups for the setup wizard (standard library only)."""
import json
import urllib.parse
import urllib.request
from dataclasses import dataclass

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
