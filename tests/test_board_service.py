import unittest
from datetime import datetime, timedelta, timezone

from transport_board.core.board_service import BoardService, Feed, Settings
from transport_board.core.domain import Departure, Mode, RowState
from transport_board.core.ports import SourceError

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
WALK = timedelta(minutes=5)  # plus the default 2 min buffer: leave 7 min before


def mins(n):
    return NOW + timedelta(minutes=n)


def dep(sched, delay=0, **kw):
    """delay=None means no live data."""
    expected = None if delay is None else mins(sched + delay)
    kw.setdefault("calls_at", frozenset({"CTR"}))
    return Departure(Mode.TRAIN, "Example Rail", "svc", "City Centre", scheduled=mins(sched), expected=expected, **kw)


class FakeClock:
    now_value = NOW

    def now(self):
        return self.now_value


class StubSource:
    def __init__(self, departures):
        self.departures = departures
        self.fail = False

    def get_departures(self, origin):
        if self.fail:
            raise SourceError("feed down")
        return self.departures


class Recorder:
    def show(self, snapshot):
        self.snapshot = snapshot


def board(*departures):
    clock, source, display = FakeClock(), StubSource(list(departures)), Recorder()
    service = BoardService([Feed("train", source, "ORIGIN", WALK)], display, clock, Settings(frozenset({"CTR"})))
    return service, clock, source


def one_row(departure):
    (row,) = board(departure)[0].refresh().rows
    return row


class RowStates(unittest.TestCase):
    def test_on_time(self):
        row = one_row(dep(20))
        self.assertEqual(row.state, RowState.ON_TIME)
        self.assertEqual(row.leave_by, mins(13))

    def test_delayed_uses_expected_time(self):
        row = one_row(dep(20, delay=4))
        self.assertEqual(row.state, RowState.DELAYED)
        self.assertEqual(row.delay_minutes, 4)
        self.assertEqual(row.leave_by, mins(17))

    def test_go_now_window_edges(self):
        self.assertEqual(one_row(dep(9)).state, RowState.GO_NOW)  # leave in 2
        self.assertEqual(one_row(dep(7)).state, RowState.GO_NOW)  # leave in 0
        self.assertEqual(one_row(dep(10)).state, RowState.ON_TIME)  # leave in 3

    def test_delayed_and_go_now_shows_both(self):
        row = one_row(dep(5, delay=3))
        self.assertEqual(row.state, RowState.GO_NOW)
        self.assertEqual(row.delay_minutes, 3)

    def test_missed(self):
        self.assertEqual(one_row(dep(6)).state, RowState.MISSED)

    def test_cancelled(self):
        self.assertEqual(one_row(dep(20, cancelled=True)).state, RowState.CANCELLED)

    def test_scheduled_only(self):
        row = one_row(dep(20, delay=None))
        self.assertEqual(row.state, RowState.SCHEDULED_ONLY)
        self.assertFalse(row.live)
        self.assertEqual(row.leave_by, mins(13))

    def test_crossing_midnight(self):
        service, clock, source = board()
        clock.now_value = datetime(2026, 11, 11, 23, 50, tzinfo=timezone.utc)
        after_midnight = datetime(2026, 11, 12, 0, 10, tzinfo=timezone.utc)
        source.departures = [Departure(Mode.TRAIN, "Example Rail", "svc", "City Centre", frozenset({"CTR"}), after_midnight)]
        (row,) = service.refresh().rows
        self.assertEqual(row.state, RowState.SCHEDULED_ONLY)
        self.assertEqual(row.leave_by, datetime(2026, 11, 12, 0, 3, tzinfo=timezone.utc))


class Selection(unittest.TestCase):
    def test_filters_sorts_and_picks_headline(self):
        service, _, _ = board(
            dep(40),
            dep(30, calls_at=frozenset({"APT"})),  # wrong destination
            dep(-1),  # departed
            dep(20, cancelled=True),
            dep(6),  # missed
        )
        snap = service.refresh()
        self.assertEqual([r.departure.scheduled for r in snap.rows], [mins(6), mins(20), mins(40)])
        self.assertEqual(snap.headline.departure.scheduled, mins(40))

    def test_no_headline_when_nothing_catchable(self):
        self.assertIsNone(board(dep(20, cancelled=True))[0].refresh().headline)


class Failure(unittest.TestCase):
    def test_failing_source_keeps_last_good_data_then_goes_stale(self):
        service, clock, source = board(dep(20))
        service.refresh()

        source.fail = True
        clock.now_value = mins(1)
        snap = service.refresh()
        (status,) = snap.sources
        self.assertEqual(len(snap.rows), 1)
        self.assertEqual((status.error, status.last_success, status.stale), ("feed down", NOW, False))
        self.assertFalse(snap.rows[0].stale)

        clock.now_value = mins(4)  # past the 3 min threshold
        snap = service.refresh()
        self.assertTrue(snap.sources[0].stale)
        self.assertTrue(snap.rows[0].stale)

        source.fail = False
        snap = service.refresh()
        self.assertEqual((snap.sources[0].error, snap.sources[0].stale), (None, False))

    def test_source_that_never_worked_is_stale(self):
        service, _, source = board()
        source.fail = True
        (status,) = service.refresh().sources
        self.assertEqual((status.last_success, status.stale), (None, True))


if __name__ == "__main__":
    unittest.main()
