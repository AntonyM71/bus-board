"""Fake source for demos and end-to-end runs: no network, no keys.

Times are minute offsets from the moment the source is created, so a running
demo counts down like the real thing.
"""
from __future__ import annotations

from datetime import timedelta

from transport_board.core.domain import Departure, Mode
from transport_board.core.ports import Clock

# (minutes from start, delay in minutes or None for no live data, cancelled,
#  operator, service, destination, calls_at, platform)
DEMO_RAIL = [
    (9, 0, False, "Example Rail", "City Centre", "City Centre", {"CTR"}, "1"),
    (14, 6, False, "Example Rail", "City Centre", "City Centre", {"CTR"}, "1"),
    (20, 0, False, "Example Rail", "Airport", "Airport", {"APT"}, "2"),  # filtered out
    (31, 0, True, "Example Rail", "Riverside", "Riverside", {"RVS"}, "2"),
    (44, 0, False, "Example Rail", "City Centre", "City Centre", {"CTR"}, "1"),
]
DEMO_BUS = [
    (6, 0, False, "Example Buses", "X1", "City Centre", {"fake-bus-centre"}, None),
    (16, 3, False, "Example Buses", "X1", "City Centre", {"fake-bus-centre"}, None),
    (26, None, False, "Example Buses", "X2", "City Centre", {"fake-bus-centre"}, None),
]


class FakeSource:
    def __init__(self, clock: Clock, mode: Mode, rows: list[tuple]):
        self._start = clock.now().replace(second=0, microsecond=0)
        self._mode = mode
        self._rows = rows

    def get_departures(self, origin: str) -> list[Departure]:
        out = []
        for offset, delay, cancelled, operator, service, destination, calls_at, platform in self._rows:
            scheduled = self._start + timedelta(minutes=offset)
            expected = None if delay is None else scheduled + timedelta(minutes=delay)
            out.append(Departure(self._mode, operator, service, destination,
                                 frozenset(calls_at), scheduled, expected, cancelled, platform))
        return out
