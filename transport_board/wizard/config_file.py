import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Answers:
    home: tuple[float, float]
    region: str
    stop_id: str
    stop_name: str
    stop_location: tuple[float, float]
    destinations: list[str]
    service_names: dict[str, str]  # only names the user changed
    walk_minutes: int
    buffer_minutes: int
    api_key: str
    display: str  # "eink" or "console"


def _s(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)  # a TOML basic string


def render_config(a: Answers) -> str:
    names = ", ".join(f"{_s(k)} = {_s(v)}" for k, v in a.service_names.items())
    comment = " ".join(a.stop_name.split())  # one line, so it cannot end the comment early
    return f"""# Written by the setup wizard. Git-ignored; re-run the wizard to change it.

destinations = {json.dumps(a.destinations, ensure_ascii=False)}
buffer_minutes = {a.buffer_minutes}
go_now_minutes = 2
stale_after_minutes = 3
poll_seconds = 30
display = {_s(a.display)}

bods_api_key = {_s(a.api_key.strip())}
live_window_minutes = 5
bods_gtfs_region = {_s(a.region)}
bus_service_names = {{{" " + names + " " if names else ""}}}

home = {list(a.home)}

[[feeds]]
name = "bus"
source = "bus_bods"
origin = {_s(a.stop_id)}  # {comment}
location = {list(a.stop_location)}
walk_minutes = {a.walk_minutes}
"""
