import unittest
from datetime import datetime, timedelta, timezone

try:
    from transport_board.adapters.displays.eink import EinkDisplay, render
except ImportError:  # Pillow not installed: the rest of the suite still runs
    render = None

from transport_board.core.domain import BoardRow, BoardSnapshot, Departure, Mode, RowState, SourceStatus

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)


def row(minutes, state, live=True, delay=0):
    due = NOW + timedelta(minutes=minutes)
    d = Departure(Mode.BUS, "Example Buses", "X1", "Town", frozenset(), due, due if live else None)
    return BoardRow(d, due - timedelta(minutes=7), state, delay, False)


def snapshot(*rows, headline=0, stale=False):
    status = SourceStatus("bus", NOW, None, stale)
    return BoardSnapshot(NOW, rows, rows[headline] if rows else None, (status,))


@unittest.skipIf(render is None, "Pillow not installed")
class Eink(unittest.TestCase):
    def test_every_state_renders_a_distinct_panel_sized_image(self):
        boards = {
            "empty": snapshot(),
            "on time": snapshot(row(20, RowState.ON_TIME), row(30, RowState.ON_TIME)),
            "go now": snapshot(row(8, RowState.GO_NOW), row(30, RowState.ON_TIME)),
            "cancelled": snapshot(row(20, RowState.ON_TIME), row(30, RowState.CANCELLED)),
            "timetable": snapshot(row(20, RowState.SCHEDULED_ONLY, live=False), row(30, RowState.ON_TIME)),
            "late": snapshot(row(20, RowState.ON_TIME), row(30, RowState.DELAYED, delay=12)),
            "stale": snapshot(row(20, RowState.ON_TIME), row(30, RowState.ON_TIME), stale=True),
        }
        images = {name: render(s) for name, s in boards.items()}
        for image in images.values():
            self.assertEqual((image.size, image.mode), ((250, 122), "1"))
        self.assertEqual(len({i.tobytes() for i in images.values()}), len(images))

    def test_late_text_clears_route_column(self):
        from PIL import ImageFont

        from transport_board.adapters.displays.eink import SERVICE_X
        width = ImageFont.load_default(size=16).getlength("16:23 (99 late)")
        self.assertLess(4 + width, SERVICE_X - 2)

    def test_panel_is_only_redrawn_when_the_picture_changes(self):
        pushed = []
        display = EinkDisplay(pushed.append)
        board = snapshot(row(20, RowState.ON_TIME))
        display.show(board)
        display.show(board)
        self.assertEqual(len(pushed), 1)
        display.show(snapshot(row(19, RowState.ON_TIME)))
        self.assertEqual(len(pushed), 2)


if __name__ == "__main__":
    unittest.main()
