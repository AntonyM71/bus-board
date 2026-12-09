"""E-ink display: Waveshare 2.13" e-Paper HAT V4 (250x122, black and white).

render() turns a snapshot into a 1-bit image; EinkDisplay pushes it only when
it differs from the last one, because e-paper is slow and wears with redraws.
`push` is either the real panel or a PNG writer for developing off the Pi.
"""
from __future__ import annotations

import atexit
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from transport_board.core.domain import BoardRow, BoardSnapshot, RowState

W, H = 250, 122
BLACK, WHITE = 0, 1
ROWS = 3
HEAD_H, ROW_H, FOOT_H = 44, 22, 12
SERVICE_X = 112  # route name column: clear of the widest time, "16:23 (99 late)"


def _font(size: int):
    return ImageFont.load_default(size=size)  # Pillow's bundled font: no font files to ship


def _minutes(row: BoardRow, snapshot: BoardSnapshot) -> int:
    return int((row.leave_by - snapshot.generated_at).total_seconds() // 60)


def _time(row: BoardRow) -> str:
    return f"{row.departure.due:%H:%M}" + ("" if row.live else "*")


def render(snapshot: BoardSnapshot) -> Image.Image:
    image = Image.new("1", (W, H), WHITE)
    draw = ImageDraw.Draw(image)
    big, mid, small = _font(26), _font(16), _font(11)

    # Headline band; inverted when it is time to go.
    h = snapshot.headline
    go = h is not None and h.state is RowState.GO_NOW
    ink, paper = (WHITE, BLACK) if go else (BLACK, WHITE)
    draw.rectangle((0, 0, W, HEAD_H - 1), fill=paper)
    if h is None:
        draw.text((4, 6), "No buses", font=big, fill=ink)
    else:
        draw.text((4, 0), "GO NOW" if go else f"Leave in {_minutes(h, snapshot)} min", font=big, fill=ink)
        draw.text((4, 29), f"for the {_time(h)} {h.departure.service}", font=small, fill=ink)
    draw.text((W - 4, 29), f"{snapshot.generated_at:%H:%M}", font=small, fill=ink, anchor="ra")
    draw.line((0, HEAD_H, W, HEAD_H), fill=BLACK)

    # The departures after the headline. Missed ones are no use on a screen this small.
    upcoming = [r for r in snapshot.rows if r.state is not RowState.MISSED]
    if h in upcoming:
        upcoming = upcoming[upcoming.index(h) + 1:]
    shown = upcoming[:ROWS]
    for i, r in enumerate(shown):
        top = HEAD_H + 2 + i * ROW_H
        ink = BLACK
        if r.state is RowState.GO_NOW:
            draw.rectangle((0, top, W, top + ROW_H - 2), fill=BLACK)
            ink = WHITE
        cancelled = r.state is RowState.CANCELLED
        right = "cancelled" if cancelled else f"{_minutes(r, snapshot)} min"
        late = f" ({r.delay_minutes} late)" if r.delay_minutes else ""
        draw.text((4, top + 1), _time(r) + late, font=mid, fill=ink)
        draw.text((SERVICE_X, top + 1), r.departure.service, font=mid, fill=ink)
        draw.text((W - 4, top + 1), right, font=mid, fill=ink, anchor="ra")
        if cancelled:
            draw.line((4, top + ROW_H // 2, 180, top + ROW_H // 2), fill=ink)

    # Footer: a stale source matters most, then the legend for the asterisk.
    stale = [s for s in snapshot.sources if s.stale]
    if stale:
        s = stale[0]
        since = f"since {s.last_success:%H:%M}" if s.last_success else "yet"
        foot = f"! {s.name}: {s.error or 'no update ' + since}"[:42]
    elif any(not r.live for r in shown + ([h] if h else [])):
        foot = "* timetable time, not live"
    else:
        foot = ""
    draw.text((4, H - FOOT_H), foot, font=small, fill=BLACK)
    return image


class PngPreview:
    """Stands in for the panel on a PC: writes the image, enlarged, to a PNG."""

    def __init__(self, path: Path, scale: int = 3):
        self._path, self._scale = path, scale

    def __call__(self, image: Image.Image) -> None:
        image.resize((W * self._scale, H * self._scale), Image.NEAREST).save(self._path)


class WavesharePanel:
    """The real panel. Needs the waveshare-epaper package and SPI enabled on the Pi."""

    def __init__(self, full_refresh_every: int = 60, rotate: bool = False):
        import epaper  # Pi only, so imported here rather than at the top

        self._epd = epaper.epaper("epd2in13_V4").EPD()
        self._every = full_refresh_every  # partial updates between full, ghost-clearing refreshes
        self._rotate = rotate  # for a panel mounted upside down
        self._count = 0
        atexit.register(self._epd.sleep)  # a panel left powered and idle degrades

    def __call__(self, image: Image.Image) -> None:
        if self._rotate:
            image = image.rotate(180)
        buffer = self._epd.getbuffer(image)
        if self._count % self._every == 0:
            self._epd.init()
            self._epd.displayPartBaseImage(buffer)  # full refresh; also the base for partial ones
        else:
            self._epd.displayPartial(buffer)
        self._count += 1


class EinkDisplay:
    def __init__(self, push):
        self._push = push
        self._last = None

    def show(self, snapshot: BoardSnapshot) -> None:
        image = render(snapshot)
        if image.tobytes() != self._last:
            self._push(image)
            self._last = image.tobytes()
