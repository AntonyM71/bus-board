"""Composition root: the only module that knows which concrete adapters exist.

    python -m transport_board.main [config.toml] [--once]
"""
from __future__ import annotations

import argparse
import sys
import time
import tomllib
from datetime import timedelta
from pathlib import Path

from transport_board.adapters.displays.console import ConsoleDisplay
from transport_board.adapters.sources.bus_bods import BodsSource
from transport_board.adapters.sources.fake import DEMO_BUS, DEMO_RAIL, FakeSource
from transport_board.adapters.system.clock import SystemClock
from transport_board.adapters.system.walk_time import walk_minutes
from transport_board.core.board_service import BoardService, Feed, Settings
from transport_board.core.domain import Mode

# A new adapter is one file plus one line here; config picks by name.
# live_lead: how far ahead a bus is due when live data starts to matter (walk + buffer + live window).
SOURCES = {
    "fake_rail": lambda clock, config, data_dir, live_lead: FakeSource(clock, Mode.TRAIN, DEMO_RAIL),
    "fake_bus": lambda clock, config, data_dir, live_lead: FakeSource(clock, Mode.BUS, DEMO_BUS),
    "bus_bods": lambda clock, config, data_dir, live_lead: BodsSource(
        clock, config["bods_gtfs_region"], data_dir, names=config.get("bus_service_names"),
        api_key=config.get("bods_api_key") or None, live_lead=live_lead),
}


def _eink(config: dict, data_dir: Path, preview: bool):
    # Imported here so the console display runs without Pillow installed.
    from transport_board.adapters.displays.eink import EinkDisplay, PngPreview, WavesharePanel

    if preview:
        return EinkDisplay(PngPreview(data_dir / "eink_preview.png"))
    return EinkDisplay(WavesharePanel(config.get("eink_full_refresh_every", 60), config.get("eink_rotate", False)))


DISPLAYS = {
    "console": lambda config, data_dir: ConsoleDisplay(),
    "eink": lambda config, data_dir: _eink(config, data_dir, preview=False),
    "eink_preview": lambda config, data_dir: _eink(config, data_dir, preview=True),
}


def _walk(config: dict, feed: dict, cache_file: Path) -> timedelta:
    """Routed from home when both points are configured; walk_minutes is the fallback."""
    if "home" in config and "location" in feed:
        minutes = walk_minutes(config["home"], feed["location"], cache_file)
        if minutes is not None:
            return timedelta(minutes=minutes)
    if "walk_minutes" not in feed:
        raise SystemExit(f"feed '{feed['name']}': no walk time. Set walk_minutes, or home and location.")
    return timedelta(minutes=feed["walk_minutes"])


def build(config: dict, data_dir: Path) -> BoardService:
    """data_dir holds the caches (walk time, timetable); it is the config file's folder."""
    clock = SystemClock()
    buffer = timedelta(minutes=config["buffer_minutes"])
    live_window = timedelta(minutes=config.get("live_window_minutes", 5))
    feeds = []
    for f in config["feeds"]:
        walk = _walk(config, f, data_dir / "walk_cache.json")
        source = SOURCES[f["source"]](clock, config, data_dir, walk + buffer + live_window)
        feeds.append(Feed(f["name"], source, f["origin"], walk))
    settings = Settings(
        destinations=frozenset(config["destinations"]),
        buffer=buffer,
        go_now_window=timedelta(minutes=config["go_now_minutes"]),
        stale_after=timedelta(minutes=config["stale_after_minutes"]),
    )
    return BoardService(feeds, DISPLAYS[config["display"]](config, data_dir), clock, settings)


def main(argv: list[str] | None = None) -> None:
    default = "config.toml" if Path("config.toml").exists() else "config.example.toml"
    parser = argparse.ArgumentParser()
    parser.add_argument("config", nargs="?", default=default)
    parser.add_argument("--once", action="store_true", help="show one board and exit")
    args = parser.parse_args(argv)

    config = tomllib.loads(Path(args.config).read_text(encoding="utf-8"))
    service = build(config, Path(args.config).resolve().parent)
    # ponytail: one loop, one interval for every source. Give each feed its
    # own interval when a real feed's rate limit needs it.
    errors = {}
    while True:
        snapshot = service.refresh()
        # Log each source problem once, when it changes, so it shows in journalctl.
        for s in snapshot.sources:
            if s.error != errors.get(s.name):
                print(f"{s.name}: {s.error or 'ok'}", file=sys.stderr, flush=True)
                errors[s.name] = s.error
        if args.once:
            break
        time.sleep(config["poll_seconds"])


if __name__ == "__main__":
    main()
