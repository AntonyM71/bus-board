"""The setup conversation. Asks through `Prompts`, so tests need no terminal."""
import http.client
import json
import os
import tomllib
import zipfile
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date
from pathlib import Path
from typing import Protocol, TypeVar

from transport_board.adapters.sources.bus_bods.source import _download
from transport_board.adapters.sources.bus_bods.timetable import build_cache
from transport_board.core.ports import SourceError
from transport_board.adapters.system.walk_time import walk_minutes

from . import data
from .config_file import Answers, render_config

T = TypeVar("T")
AGAIN = object()  # the "search again" choice


class Prompts(Protocol):
    def say(self, message: str) -> None: ...
    def text(self, message: str, default: str = "") -> str: ...
    def secret(self, message: str) -> str: ...
    def confirm(self, message: str, default: bool) -> bool: ...
    def select(self, message: str, choices: list[tuple[str, T]]) -> T: ...  # (label, value)
    def checkbox(self, message: str, choices: list[tuple[str, T]]) -> list[T]: ...
    def progress(self, message: str) -> AbstractContextManager[Callable[[int, int | None], None]]: ...
    # Any of these raises KeyboardInterrupt (Ctrl+C) or EOFError (Ctrl+D) when the user cancels.


def _whole(prompts: Prompts, message: str, default: int, low: int, high: int) -> int:
    while True:
        answer = prompts.text(f"{message} [{default}]", str(default)).strip() or str(default)
        if answer.isdecimal() and low <= int(answer) <= high:
            return int(answer)
        prompts.say(f"Please enter a whole number from {low} to {high}.")


def _ask_place(prompts: Prompts, geocode) -> data.Place:
    while True:
        query = prompts.text("Your address or postcode (sent to OpenStreetMap to find nearby stops)")
        try:
            places = geocode(query)
        except (OSError, http.client.HTTPException, ValueError, KeyError, AttributeError, TypeError) as e:
            # network errors, truncated reads, bad JSON, odd reply shapes
            prompts.say(f"Couldn't look up that address: {e}")
            continue
        if not places:
            prompts.say("Couldn't find that address in England. Try again, with a postcode perhaps.")
        elif len(places) == 1:
            if prompts.confirm(f"Is this right? {places[0].name}", True):
                return places[0]
        else:
            pick = prompts.select("Which one is it?", [(p.name, p) for p in places]
                                  + [("None of these, search again", AGAIN)])
            if pick is not AGAIN:
                return pick


def _ask_region(prompts: Prompts, place: data.Place) -> str:
    if place.region and prompts.confirm(f"Bus timetable region: {data.REGIONS[place.region]}. Right?", True):
        return place.region
    return prompts.select("Which region?", [(label, key) for key, label in data.REGIONS.items()])


def _old_key(path: Path) -> str:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8")).get("bods_api_key", "")
    except (OSError, ValueError):
        return ""


def run(prompts: Prompts, data_dir: Path, today: date, *,
        geocode=data.geocode, download=_download, walk=walk_minutes) -> bool:
    """True when config.toml was written."""
    config_path = data_dir / "config.toml"
    part = data_dir / "timetable_download.zip.part"
    # Only files this run makes, and only if new: data_dir may be shared with a running board.
    # The .part is the wizard's alone, so it always goes, even one a killed run left.
    made = [p for p in [data_dir / "walk_cache.json"] if not p.exists()]
    done = False
    try:
        old_key = ""
        if config_path.exists():
            if not prompts.confirm("A config.toml already exists. Replace it?", False):
                prompts.say("Keeping your existing config.toml.")
                return False
            old_key = _old_key(config_path)

        place = _ask_place(prompts, geocode)
        region = _ask_region(prompts, place)

        try:
            with prompts.progress("Downloading the timetable") as progress:
                download(region, part, progress)
        except (OSError, http.client.HTTPException) as e:
            prompts.say(f"Couldn't download the timetable: {e}")
            return False

        prompts.say("Finding the bus stops near you (a few minutes on a Pi Zero)...")
        try:
            stops = data.nearby_stops(part, place.lat, place.lon, 600, today)
            if not stops:
                prompts.say("None close by. Looking a little further (a few more minutes)...")
                stops = data.nearby_stops(part, place.lat, place.lon, 1200, today)
        except zipfile.BadZipFile:
            prompts.say("The timetable download looks damaged. Run the wizard again.")
            return False
        if not stops:
            prompts.say("No bus stops with services within 1.2 km of that address.")
            return False
        stop_id = prompts.select("Which stop do you leave from?", [
            (f"{s.name}   {s.distance_m} m   {', '.join(s.services)} -> {', '.join(s.headsigns)}", s.stop_id)
            for s in stops])
        stop = next(s for s in stops if s.stop_id == stop_id)

        prompts.say("Reading the timetable for that stop (this can take a few minutes)...")
        try:
            cache = build_cache(part, stop.stop_id, today)
        except (zipfile.BadZipFile, SourceError):
            prompts.say("The timetable download looks damaged. Run the wizard again.")
            return False

        found = data.destinations(cache)
        while not (picked := prompts.checkbox("Where do you want to go? (Space to tick, Enter to finish)", [
                (f"{d.headsign}   {', '.join(d.services)}   {d.per_day} a day", d.headsign) for d in found])):
            prompts.say("Tick at least one.")
        stop_codes, warn = data.destination_stops(cache, set(picked))
        if warn:
            prompts.say("Some other buses that pass the same stops may appear too.")

        names = {}
        for service in sorted({c["service"] for c in cache["calls"]}):  # the board's own keys
            name = prompts.text(f"{service}: name to show on the board (Enter to keep {service})", "").strip()
            if name and name != service:
                names[service] = name

        home, there = [place.lat, place.lon], [stop.lat, stop.lon]
        guess = walk(home, there, data_dir / "walk_cache.json")
        if guess is not None:
            prompts.say(f"The walk looks like about {guess} minutes.")
        walking = _whole(prompts, "Minutes to walk to the stop", guess if guess is not None else 5, 1, 60)
        buffer = _whole(prompts, "Minutes to spare at the stop", 2, 0, 30)

        if old_key and prompts.confirm("Keep the API key you already have?", True):
            key = old_key
        else:
            prompts.say("An API key from the BODS site (free) gives live times. Enter to skip.")
            key = prompts.secret("BODS API key").strip()
        display = prompts.select("Which display?", [
            ('Waveshare 2.13" e-ink HAT', "eink"), ("Console (text in the terminal)", "console")])

        cache_path = data_dir / f"timetable_{stop.stop_id}.json"
        if not cache_path.exists():
            made.append(cache_path)
        cache_path.write_text(json.dumps(cache), encoding="utf-8")
        config_path.write_text(render_config(Answers(
            (place.lat, place.lon), region, stop.stop_id, stop.name, (stop.lat, stop.lon), stop_codes,
            names, walking, buffer, key, display)), encoding="utf-8")
        try:
            os.chmod(config_path, 0o600)
        except OSError:
            pass  # Windows
        done = True
        prompts.say(f"Stop: {stop.name} ({stop.stop_id})\n"
                    f"Destinations: {', '.join(picked)}\n"
                    f"Walk {walking} min, {buffer} min to spare. Display: {display}.")
        prompts.say(f"Written {config_path}. Next: sudo systemctl restart bus-board "
                    "(first setup: setup.sh carries on by itself).")
        return True
    except (KeyboardInterrupt, EOFError):
        prompts.say("Cancelled, nothing written.")
        return False
    finally:
        part.unlink(missing_ok=True)
        if not done:
            for p in made:
                p.unlink(missing_ok=True)
