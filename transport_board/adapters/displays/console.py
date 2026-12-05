"""Console display: prints the snapshot. For development and tests."""
from __future__ import annotations

from transport_board.core.domain import BoardRow, BoardSnapshot, Mode, RowState


def _minutes(row: BoardRow, snapshot: BoardSnapshot) -> int:
    return int((row.leave_by - snapshot.generated_at).total_seconds() // 60)


class ConsoleDisplay:
    def show(self, snapshot: BoardSnapshot) -> None:
        h = snapshot.headline
        if h is None:
            headline = "Nothing to catch"
        else:
            lead = "Go now" if h.state is RowState.GO_NOW else f"Leave in {_minutes(h, snapshot)} min"
            headline = f"{lead} for the {h.departure.due:%H:%M} {h.departure.service}"
        print(f"\n{snapshot.generated_at:%H:%M:%S}  {headline}")

        for mode in Mode:
            rows = [r for r in snapshot.rows if r.departure.mode is mode]
            if rows:
                print(mode.name)
            for r in rows:
                d = r.departure
                notes = [r.state.name]
                if r.delay_minutes and r.state is not RowState.DELAYED:
                    notes.append(f"+{r.delay_minutes} late")
                if not r.live and r.state is not RowState.SCHEDULED_ONLY:
                    notes.append("timetable only")
                if r.stale:
                    notes.append("STALE")
                leave = "" if r.state in (RowState.CANCELLED, RowState.MISSED) else f"leave in {_minutes(r, snapshot)} min"
                print(f"  {d.due:%H:%M}  {d.service:<14} {d.destination:<12} {leave:<16} {', '.join(notes)}")

        for s in snapshot.sources:
            if s.error or s.stale:
                last = f"{s.last_success:%H:%M:%S}" if s.last_success else "never"
                print(f"! {s.name}: {s.error or 'stale'} (last update {last})")
        for d in snapshot.disruptions:
            print(f"* {d.message}")
