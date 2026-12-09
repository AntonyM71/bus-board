"""Live bus positions from BODS (SIRI-VM), and lateness worked out from them.

BODS gives where each bus is, not when it will reach a stop, so the expected
time at the stop is derived by placing the bus on its timetabled path.
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta

NS = {"s": "http://www.siri.org.uk/siri"}
MAX_OFF_ROUTE_M = 300


def expected_at_stop(path: list[tuple[float, float, datetime, timedelta]], at: int,
                     lat: float, lon: float, recorded_at: datetime) -> datetime | None:
    """When the bus at (lat, lon) should reach path[at].

    Each path entry is (lat, lon, timetabled departure, timetabled waiting time there).
    A late bus is assumed to catch up only by the waiting time at the stops still
    ahead of it, ours included, and never to become early. An early bus stays early.

    None if the position is more than MAX_OFF_ROUTE_M from every path segment.
    A bus already past the stop gets a time before recorded_at.
    """
    # ponytail: flat-earth metres around the bus; fine over a few kilometres.
    kx = math.cos(math.radians(lat)) * 111320

    def xy(p_lat, p_lon):
        return (p_lon - lon) * kx, (p_lat - lat) * 110540

    best = None  # (distance, scheduled time at the nearest point, segment index, fraction along it)
    segments = list(zip(path, path[1:])) or [(path[0], path[0])]
    for i, ((a_lat, a_lon, a_t, _), (b_lat, b_lon, b_dep, b_wait)) in enumerate(segments):
        b_t = b_dep - b_wait  # drive to the next stop's arrival: its wait is what a late bus can cut
        (ax, ay), (bx, by) = xy(a_lat, a_lon), xy(b_lat, b_lon)
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        f = 0.0 if length2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length2))
        distance = math.hypot(ax + f * dx, ay + f * dy)  # the bus is at the origin
        if best is None or distance < best[0]:
            best = (distance, a_t + (b_t - a_t) * f, i, f)
    if best is None or best[0] > MAX_OFF_ROUTE_M:
        return None
    _, best_t, i, f = best
    late = recorded_at - best_t
    if late > timedelta(0):
        # Waits from the segment's end stop to ours. A bus standing at a stop is timed against
        # its arrival there, so time already spent waiting shows up as lateness.
        late = max(late - sum((p[3] for p in path[i + 1:at + 1]), timedelta(0)), timedelta(0))
    return path[at][2] + late


@dataclass(frozen=True)
class VehicleReport:
    noc: str
    origin_ref: str | None
    origin_aimed: datetime | None  # timezone-aware
    recorded_at: datetime  # timezone-aware
    lat: float
    lon: float


def parse_siri_vm(xml: bytes) -> list[VehicleReport]:
    reports = []
    for a in ET.fromstring(xml).iterfind(".//s:VehicleActivity", NS):

        def text(path):
            el = a.find(path, NS)
            return el.text.strip() if el is not None and el.text else None

        recorded, noc = text("s:RecordedAtTime"), text(".//s:OperatorRef")
        lat, lon = text(".//s:VehicleLocation/s:Latitude"), text(".//s:VehicleLocation/s:Longitude")
        if not (recorded and noc and lat and lon):
            continue
        aimed = text(".//s:OriginAimedDepartureTime")
        # One bad report from one operator must not cost the rest of the response.
        try:
            report = VehicleReport(
                noc=noc,
                origin_ref=text(".//s:OriginRef"),
                origin_aimed=datetime.fromisoformat(aimed) if aimed else None,
                recorded_at=datetime.fromisoformat(recorded),
                lat=float(lat),
                lon=float(lon),
            )
        except ValueError:
            continue
        times = [report.recorded_at] + ([report.origin_aimed] if report.origin_aimed else [])
        if all(t.tzinfo is not None for t in times):  # times without an offset can't be compared
            reports.append(report)
    return reports
