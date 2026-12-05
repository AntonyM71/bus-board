"""Board service: poll sources, filter, leave-by, states, staleness."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from transport_board.core.domain import (
    BoardRow,
    BoardSnapshot,
    Departure,
    RowState,
    SourceStatus,
)
from transport_board.core.ports import Clock, DepartureSource, Display


@dataclass(frozen=True)
class Feed:
    """One source polled for one origin, with the walk time to that origin."""

    name: str
    source: DepartureSource
    origin: str
    walk: timedelta


@dataclass(frozen=True)
class Settings:
    destinations: frozenset[str]  # codes that count as "into town"
    buffer: timedelta = timedelta(minutes=2)
    go_now_window: timedelta = timedelta(minutes=2)
    stale_after: timedelta = timedelta(minutes=3)


class BoardService:
    """Implements the BoardCommands port."""

    def __init__(self, feeds: list[Feed], display: Display, clock: Clock, settings: Settings):
        self._feeds = feeds
        self._display = display
        self._clock = clock
        self._settings = settings
        self._last_good: dict[str, tuple[list[Departure], datetime]] = {}
        self._errors: dict[str, str] = {}

    def refresh(self) -> BoardSnapshot:
        now = self._clock.now()
        for feed in self._feeds:
            # Any exception, not just SourceError: an adapter bug must not
            # take down an always-on board. The message reaches the display
            # through SourceStatus.error.
            try:
                self._last_good[feed.name] = (feed.source.get_departures(feed.origin), now)
                self._errors.pop(feed.name, None)
            except Exception as e:
                self._errors[feed.name] = str(e) or type(e).__name__
        snapshot = self._build(now)
        self._display.show(snapshot)
        return snapshot

    def _build(self, now: datetime) -> BoardSnapshot:
        s = self._settings
        rows, statuses = [], []
        for feed in self._feeds:
            departures, fetched = self._last_good.get(feed.name, ([], None))
            stale = fetched is None or now - fetched > s.stale_after
            statuses.append(SourceStatus(feed.name, fetched, self._errors.get(feed.name), stale))
            rows += [
                self._row(d, feed.walk, now, stale)
                for d in departures
                if d.due >= now and d.calls_at & s.destinations
            ]
        rows.sort(key=lambda r: r.departure.due)
        catchable = (r for r in rows if r.state not in (RowState.CANCELLED, RowState.MISSED))
        return BoardSnapshot(now, tuple(rows), next(catchable, None), tuple(statuses))

    def _row(self, d: Departure, walk: timedelta, now: datetime, stale: bool) -> BoardRow:
        s = self._settings
        leave_by = d.due - walk - s.buffer
        delay = max(0, int((d.due - d.scheduled).total_seconds() // 60))
        if d.cancelled:
            state = RowState.CANCELLED
        elif leave_by < now:
            state = RowState.MISSED
        elif leave_by - now <= s.go_now_window:
            state = RowState.GO_NOW
        elif d.expected is None:
            state = RowState.SCHEDULED_ONLY
        elif delay:
            state = RowState.DELAYED
        else:
            state = RowState.ON_TIME
        return BoardRow(d, leave_by, state, delay, stale)
