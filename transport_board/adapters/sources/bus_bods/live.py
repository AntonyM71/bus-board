"""Live bus positions from BODS (SIRI-VM), and lateness worked out from them.

BODS gives where each bus is, not when it will reach a stop, so the expected
time at the stop is derived by placing the bus on its timetabled path.

LiveTracker is the way in: given the timetabled calls coming up, it decides
whether to ask the feed, matches the buses it reports to journeys, and returns
an expected time per call.
"""
from __future__ import annotations

import math
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .timetable import hms

NS = {"s": "http://www.siri.org.uk/siri"}
MAX_OFF_ROUTE_M = 300
LIVE_URL = "https://data.bus-data.dft.gov.uk/api/v1/datafeed/?boundingBox={},{},{},{}&api_key={}"
LATE_GRACE = timedelta(minutes=30)  # a late bus can still be coming after its scheduled time
MAX_REPORT_AGE = timedelta(minutes=5)
LIVE_MIN_INTERVAL = timedelta(seconds=60)
LIVE_BACKOFF_MAX = timedelta(minutes=15)
BBOX_MARGIN = 0.01  # degrees, about 1 km
UPSTREAM_SLACK = timedelta(minutes=5)  # extra route covered, for buses running late


def fetch_siri(bbox: tuple[float, float, float, float], api_key: str) -> bytes:
    request = urllib.request.Request(LIVE_URL.format(*bbox, api_key), headers={"User-Agent": "transport-board"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read()


class LiveTracker:
    """Follows the buses near our stop and turns their positions into expected times.

    Asks the feed only while a bus is close to its leave-by time or already being
    followed, at most once a minute, backing off after failures. Status changes
    go to stderr, with the API key masked.
    """

    def __init__(self, fetch: Callable[[tuple, str], bytes], api_key: str, live_lead: timedelta):
        self._fetch = fetch
        self._api_key = api_key
        self._live_lead = live_lead  # walk + buffer + live window, from config
        self._reports: list[VehicleReport] = []  # the last parsed vehicle reports
        self._last_fetch: datetime | None = None
        self._next_try: datetime | None = None  # set while backing off after a failure
        self._backoff = timedelta(0)
        self._status: str | None = None
        self._estimates: dict[tuple, datetime] = {}  # (noc, origin departure) -> last expected time

    def expected(self, calls: list[tuple[dict, datetime, datetime]], now: datetime) -> list[datetime | None]:
        """For each (cached call, scheduled time, service day start): its expected time, or None if no bus matches."""
        # Last estimate per journey, kept a while after it passes so a departed bus stays departed.
        self._estimates = {k: t for k, t in self._estimates.items() if t > now - LATE_GRACE}

        # Calls keyed the way the live feed describes a journey; a shared key is ambiguous, so dropped.
        by_key: dict[tuple, int | None] = {}  # -> index into calls
        for i, (c, _, start) in enumerate(calls):
            if c.get("path"):
                key = (c["noc"], start + hms(c["origin_time"]))
                by_key[key] = None if key in by_key else i

        # Only buses near their leave-by time, or already being followed, are worth a request.
        needed = [calls[i] for key, i in by_key.items() if i is not None and (
            now <= calls[i][1] <= now + self._live_lead or self._estimates.get(key, now) > now)]
        if needed:
            self._poll(needed, now)

        # Reports that could be one of our journeys: same operator and start time, and the
        # same first stop when the report gives one.
        candidates = [
            r for r in self._reports
            if r.origin_aimed and now - r.recorded_at <= MAX_REPORT_AGE
            and by_key.get((r.noc, r.origin_aimed)) is not None
            and (not r.origin_ref or r.origin_ref == calls[by_key[(r.noc, r.origin_aimed)]][0]["origin"])
        ]
        reporting = Counter((r.noc, r.origin_aimed) for r in candidates)
        expected: list[datetime | None] = [None] * len(calls)
        for r in candidates:
            key = (r.noc, r.origin_aimed)
            if reporting[key] > 1:  # two buses claiming one journey: trust neither
                continue
            i = by_key[key]
            c, _, start = calls[i]
            path = [(lat, lon, start + hms(t), timedelta(seconds=w)) for lat, lon, t, w in c["path"]]
            when = expected_at_stop(path, c["at"], r.lat, r.lon, r.recorded_at)
            if when is not None:
                expected[i] = self._estimates[key] = when
        for key, i in by_key.items():
            # A bus seen passing the stop stays gone even once it has left the path.
            if i is not None and expected[i] is None and self._estimates.get(key, now) < now:
                expected[i] = self._estimates[key]
        return expected

    def _poll(self, needed: list, now: datetime) -> None:
        """Refresh the reports, if the once-a-minute limit and any backoff allow."""
        due = self._last_fetch is None or now - self._last_fetch >= LIVE_MIN_INTERVAL
        if not due or (self._next_try is not None and now < self._next_try):
            return
        self._last_fetch = now
        try:
            self._reports = parse_siri_vm(self._fetch(_bbox(needed, self._live_lead + UPSTREAM_SLACK), self._api_key))
            self._backoff, self._next_try = timedelta(0), None
            self._report("bus live data ok")
        except Exception as e:
            self._backoff = min(max(self._backoff * 2, timedelta(minutes=1)), LIVE_BACKOFF_MAX)
            self._next_try = now + self._backoff
            reason = (str(e) or type(e).__name__).replace(self._api_key, "***")
            self._report(f"bus live data unavailable: {reason}")

    def _report(self, message: str) -> None:
        if message != self._status:
            print(message, file=sys.stderr, flush=True)
            self._status = message


def _bbox(needed: list, reach: timedelta) -> tuple[float, float, float, float]:
    """(min_lon, min_lat, max_lon, max_lat) around the last `reach` of route before the stop.

    Only that stretch matters: a bus further upstream isn't due before its leave-by
    window, and gets picked up as it comes closer.
    """
    points = []
    for c, _, _ in needed:
        stop = hms(c["path"][c["at"]][2])
        points += [(lat, lon) for lat, lon, t, _ in c["path"] if stop - hms(t) <= reach]
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    return (min(lons) - BBOX_MARGIN, min(lats) - BBOX_MARGIN, max(lons) + BBOX_MARGIN, max(lats) + BBOX_MARGIN)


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
