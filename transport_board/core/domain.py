"""Domain types. Plain immutable data: no I/O, no presentation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class Mode(Enum):
    BUS = "bus"
    TRAIN = "train"


class RowState(Enum):
    """One primary state per row, highest precedence first.

    A row can also be delayed or timetable-only at the same time as GO_NOW or
    MISSED; BoardRow.delay_minutes and BoardRow.live carry those facts.
    """

    CANCELLED = "cancelled"
    MISSED = "missed"  # leave-by has passed, service not yet departed
    GO_NOW = "go_now"
    SCHEDULED_ONLY = "scheduled_only"  # no live data for this service
    DELAYED = "delayed"
    ON_TIME = "on_time"


@dataclass(frozen=True)
class Departure:
    """What a source adapter produces. All datetimes are timezone-aware."""

    mode: Mode
    operator: str
    service: str  # e.g. "indigo", or the train's final destination
    destination: str  # display name
    calls_at: frozenset[str]  # CRS / ATCO codes this service calls at
    scheduled: datetime
    expected: datetime | None = None  # None = feed gave no live time
    cancelled: bool = False
    platform: str | None = None  # platform or stop

    @property
    def due(self) -> datetime:
        return self.expected or self.scheduled


@dataclass(frozen=True)
class BoardRow:
    departure: Departure
    leave_by: datetime
    state: RowState
    delay_minutes: int  # 0 when on time or no live data
    stale: bool  # the source behind this row has stopped updating

    @property
    def live(self) -> bool:
        return self.departure.expected is not None


@dataclass(frozen=True)
class SourceStatus:
    name: str
    last_success: datetime | None  # None = never succeeded
    error: str | None  # message from the most recent poll, if it failed
    stale: bool  # last success is older than the stale threshold


@dataclass(frozen=True)
class Disruption:
    source: str
    message: str


@dataclass(frozen=True)
class BoardSnapshot:
    """The finished board. Displays render this and nothing else."""

    generated_at: datetime
    rows: tuple[BoardRow, ...]  # sorted by due time, both modes mixed
    headline: BoardRow | None  # earliest catchable row
    sources: tuple[SourceStatus, ...]
    # ponytail: nothing fills this yet. Wire it up in the rail adapter step,
    # once a recorded response shows what disruption messages look like.
    disruptions: tuple[Disruption, ...] = ()
