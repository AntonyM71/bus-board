"""Ports: the interfaces the core owns. Adapters implement or call these."""
from __future__ import annotations

from datetime import datetime
from typing import Protocol

from transport_board.core.domain import BoardSnapshot, Departure


class SourceError(Exception):
    """Raised by a DepartureSource when it cannot fetch. Message is shown to humans."""


class DepartureSource(Protocol):
    """Driven. Translates one feed into Departures; no filtering, no leave-by logic."""

    def get_departures(self, origin: str) -> list[Departure]: ...


class Display(Protocol):
    """Driven. Receives the whole snapshot every time."""

    def show(self, snapshot: BoardSnapshot) -> None: ...


class Clock(Protocol):
    """Driven. Must return a timezone-aware datetime."""

    def now(self) -> datetime: ...


class BoardCommands(Protocol):
    """Driving. What input adapters (touch, keyboard) may ask the core to do."""

    # ponytail: refresh only. Add switch_destination once the owner answers
    # "City Centre, Airport or both" and there is something to switch between.
    def refresh(self) -> BoardSnapshot: ...
