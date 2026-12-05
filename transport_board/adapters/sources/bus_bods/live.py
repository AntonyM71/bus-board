"""Live bus positions from BODS (SIRI-VM), and lateness worked out from them.

BODS gives where each bus is, not when it will reach a stop, so the expected
time at the stop is derived by placing the bus on its timetabled path.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime

NS = {"s": "http://www.siri.org.uk/siri"}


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
        reports.append(VehicleReport(
            noc=noc,
            origin_ref=text(".//s:OriginRef"),
            origin_aimed=datetime.fromisoformat(aimed) if aimed else None,
            recorded_at=datetime.fromisoformat(recorded),
            lat=float(lat),
            lon=float(lon),
        ))
    return reports
