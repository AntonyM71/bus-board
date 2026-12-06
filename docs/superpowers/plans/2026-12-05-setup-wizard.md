# Setup Wizard and Guide Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A newcomer goes from parts on the desk to a running board with `git clone` and `sh deploy/setup.sh`, which starts a wizard that writes `config.toml` from an address, without the user ever seeing a stop code.

**Architecture:** A new package `transport_board/wizard/` sits beside `main.py` at composition-root level. `data.py` holds pure, testable functions (address lookup, region, nearby stops, destinations). `config_file.py` renders the TOML. `flow.py` runs the conversation through a small `Prompts` interface. `prompts.py` implements that interface with `questionary` and `rich`, and tests swap in a scripted one. The wizard reuses the bus adapter's timetable code and writes the timetable cache the board already reads.

**Tech Stack:** Python 3.11+, `questionary` and `rich` (wizard only, owner-approved), standard library otherwise, `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-05-setup-wizard-design.md`

## Global Constraints

- Python 3.11 floor. New packages: `questionary` and `rich` only, imported only inside `transport_board/wizard/prompts.py` and `__main__.py`, so the board and all tests run without them.
- Standard library for everything else; ask the owner before adding anything.
- `core/` is unchanged; `tests/test_architecture.py` keeps passing.
- Public repo: tests, docs and examples use made-up places (`High Street`, `City Centre`, `X1`); never the owner's stop, town, address, key or Pi username.
- Buses in England only. The wizard sets up one bus feed; rail stays out.
- Runs on a Pi Zero 2 W: stream the timetable zip, never load `stop_times.txt` whole.
- No test touches the network.
- Test command: `python -m unittest discover tests`.

## Review Focus

1. **An address OpenStreetMap can't find, or a typo.** The wizard says so and asks again; it never crashes. (Task 5, `test_unknown_address_asks_again`.)
2. **The download fails halfway** (Wi-Fi drops). A clear message, nothing written, the partial file removed. (Task 5, `test_download_failure_writes_nothing`.)
3. **Ctrl+C at any question.** It exits with nothing written. (Task 5, `test_cancel_writes_nothing`.)
4. **Running it again on a working board.** The existing config stays unless they say replace; the existing key can be kept. (Task 5, `test_existing_config_kept_on_no`, `test_replace_keeps_old_key`.)
5. **Awkward text**: a stop or service name with quotes or accents, or an API key pasted with spaces or a newline. The config still parses, and the key is stripped. (Task 4, `test_awkward_text_round_trips`.)

---

### Task 1: Finding the address and region

**Files:**
- Create: `transport_board/wizard/__init__.py` (empty), `transport_board/wizard/data.py`
- Test: `tests/test_wizard_data.py`

**Interfaces:**
- Produces, in `data.py`:

```python
@dataclass(frozen=True)
class Place:
    name: str           # Nominatim display_name
    lat: float
    lon: float
    region: str | None  # BODS region name, from state_district via region_for

REGIONS: dict[str, str]  # BODS region name -> label, in this order:
# north_east "North East", north_west "North West", yorkshire "Yorkshire and the Humber",
# east_midlands "East Midlands", west_midlands "West Midlands", east_anglia "East of England",
# south_east "South East", south_west "South West", london "London"

def region_for(state_district: str | None) -> str | None: ...
def geocode(query: str, fetch_json=_get_json) -> list[Place]: ...
```

`geocode` asks `https://nominatim.openstreetmap.org/search` with `q`, `format=json`, `addressdetails=1`, `limit=5`, `countrycodes=gb`, header `User-Agent: transport-board`, and keeps only results whose `address.state == "England"`. `fetch_json(url: str) -> object` is the injectable network call. `region_for` also maps `"Greater London"` to `london` and is case-insensitive.

- [ ] **Step 1: Write the failing tests**

```python
def test_region_for_maps_osm_names_to_bods(self):
    self.assertEqual(region_for("East of England"), "east_anglia")
    self.assertEqual(region_for("Yorkshire and the Humber"), "yorkshire")
    self.assertEqual(region_for("Greater London"), "london")
    self.assertEqual(region_for("east midlands"), "east_midlands")
    self.assertIsNone(region_for("Wales"))
    self.assertIsNone(region_for(None))

def test_geocode_keeps_english_results_with_region(self):
    answer = [
        {"display_name": "1 High Street, Sometown", "lat": "52.0", "lon": "-1.0",
         "address": {"state": "England", "state_district": "East Midlands"}},
        {"display_name": "High Street, Cardiff", "lat": "51.4", "lon": "-3.1",
         "address": {"state": "Wales"}},
    ]
    seen = []
    places = geocode("1 High Street", fetch_json=lambda url: seen.append(url) or answer)
    self.assertEqual(places, [Place("1 High Street, Sometown", 52.0, -1.0, "east_midlands")])
    self.assertIn("addressdetails=1", seen[0])
    self.assertIn("q=1+High+Street", seen[0])

def test_geocode_with_no_results_is_empty(self):
    self.assertEqual(geocode("zzzz", fetch_json=lambda url: []), [])
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_wizard_data -v`
Expected: FAIL with `ModuleNotFoundError: transport_board.wizard`.

- [ ] **Step 3: Implement `Place`, `REGIONS`, `region_for`, `geocode` and `_get_json` in `data.py`**

Build the query with `urllib.parse.urlencode`; `_get_json` uses `urllib.request` with a 15 s timeout.

- [ ] **Step 4: Run to verify they pass**

Run: `python -m unittest tests.test_wizard_data -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add transport_board/wizard tests/test_wizard_data.py
git commit -m "wizard: address lookup and region"
```

### Task 2: Nearby stops from the timetable

**Files:**
- Modify: `transport_board/adapters/sources/bus_bods/timetable.py` (extract the calendar logic)
- Modify: `transport_board/wizard/data.py`
- Test: `tests/test_wizard_data.py`

**Interfaces:**
- Produces, in `timetable.py`: `running_services(calendar_rows, calendar_date_rows, days: list[date]) -> dict[str, set[str]]` (service_id → `YYYYMMDD` dates it runs among `days`), lifted from `build_cache`, which then calls it.
- Produces, in `data.py`:

```python
@dataclass(frozen=True)
class NearbyStop:
    stop_id: str
    name: str
    lat: float
    lon: float
    distance_m: int
    services: tuple[str, ...]   # route_short_name (or long name if empty), sorted, distinct
    headsigns: tuple[str, ...]  # trip_headsign, sorted, distinct

def nearby_stops(gtfs_zip: Path, lat: float, lon: float, radius_m: int, today: date,
                 limit: int = 8) -> list[NearbyStop]: ...
```

Stops from `stops.txt` within `radius_m` (straight-line metres), nearest first, at most `limit`. One pass over `stop_times.txt` keeps rows for those stop ids with `pickup_type != "1"` (prefilter raw lines with one compiled `bytes` regex alternation of the ids before parsing). A stop is kept only if some trip picking up there runs on a day from today to today + 7 (`running_services`).

- [ ] **Step 1: Write the failing tests**

Use the made-up feed `GTFS` from `tests/test_bus_bods.py` (import it), written to a temp zip as `BusBods.setUp` does. Its stops: `BEFORE (52.0,-1.0)`, `STOP (52.0,-0.99)`, `TOWN (52.0,-0.98)`, about 685 m apart.

```python
def test_nearby_stops_lists_services_and_headsigns(self):
    (stop,) = nearby_stops(self.zip, 52.001, -0.99, 600, WED)   # about 110 m north of STOP
    self.assertEqual((stop.stop_id, stop.name, stop.services, stop.headsigns), ("STOP", "Stop", ("X1",), ("Town",)))
    self.assertLess(abs(stop.distance_m - 111), 5)

def test_nearby_stops_sorted_and_limited(self):
    stops = nearby_stops(self.zip, 52.0, -0.985, 1200, WED)     # between STOP and TOWN
    self.assertEqual({s.stop_id for s in stops}, {"STOP", "TOWN"})
    self.assertEqual(len(nearby_stops(self.zip, 52.0, -0.985, 1200, WED, limit=1)), 1)

def test_stop_with_only_set_down_or_expired_trips_is_dropped(self):
    # DEPOT is only ever a set-down point; NOT_STOP's only trip has no calendar.
    self.assertEqual(nearby_stops(self.zip, 52.1, -0.98, 300, WED), [])
```

If `TOWN` has no boarding trip in the fixture, the second test's expected set is `{"STOP"}`: run it and use the fixture's truth, recording the ruling.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_wizard_data -v`
Expected: FAIL with `ImportError` for `nearby_stops`.

- [ ] **Step 3: Extract `running_services`, then implement `nearby_stops`**

Distance: the same flat-earth formula as `bus_bods/live.py`.

- [ ] **Step 4: Run the suite**

Run: `python -m unittest discover tests`
Expected: all pass (the `build_cache` tests prove the extraction changed nothing).

- [ ] **Step 5: Commit**

```bash
git add transport_board tests/test_wizard_data.py
git commit -m "wizard: nearby stops from the timetable"
```

### Task 3: Destinations as places

**Files:**
- Modify: `transport_board/wizard/data.py`
- Test: `tests/test_wizard_data.py`

**Interfaces:**
- Consumes: the cache dict from `build_cache` (each call has `destination` = headsign, `service`, `calls_at` = stops after ours in order, `dates`).
- Produces:

```python
@dataclass(frozen=True)
class Destination:
    headsign: str
    services: tuple[str, ...]
    per_day: int  # most calls with this headsign on any single date in the cache

def destinations(cache: dict) -> list[Destination]: ...  # busiest first
def destination_stops(cache: dict, picked: set[str]) -> tuple[list[str], bool]: ...
```

`destination_stops` returns `(stop ids for config "destinations", warn)`, per the spec's distinguishing-stops rule:

```text
candidates = stops in calls_at of picked calls − stops in calls_at of unpicked calls
uncovered  = picked calls
while uncovered and candidates cover any of them:
    take the candidate covering the most uncovered calls (ties: alphabetical); remove those calls
for each call still uncovered: add its last calls_at stop; warn = True
return sorted(chosen), warn
```

- [ ] **Step 1: Write the failing tests**

Build caches by hand with a helper `c(headsign, service, calls_at, dates=("20261111",))`.

```python
def test_destinations_counts_busiest_day(self):
    cache = {"calls": [c("City Centre", "X1", ["A", "CC"]), c("City Centre", "X2", ["CC"]),
                       c("City Centre", "X1", ["A", "CC"], dates=("20261112",)), c("Airport", "X1", ["A", "AP"])]}
    self.assertEqual(destinations(cache), [Destination("City Centre", ("X1", "X2"), 2), Destination("Airport", ("X1",), 1)])

def test_destination_stops_uses_stops_only_picked_buses_reach(self):
    cache = {"calls": [c("City Centre", "X1", ["A", "CC"]), c("Airport", "X1", ["A", "AP"])]}
    self.assertEqual(destination_stops(cache, {"City Centre"}), (["CC"], False))
    self.assertEqual(destination_stops(cache, {"Airport"}), (["AP"], False))

def test_destination_stops_falls_back_to_final_stop_and_warns(self):
    # Every stop the City Centre bus reaches, the Airport bus reaches too.
    cache = {"calls": [c("City Centre", "X1", ["A", "CC"]), c("Airport", "X1", ["A", "CC", "AP"])]}
    self.assertEqual(destination_stops(cache, {"City Centre"}), (["CC"], True))

def test_destination_stops_covers_short_trips(self):
    cache = {"calls": [c("City Centre", "X1", ["A", "CC"]), c("City Centre", "X1", ["A"]),
                       c("Airport", "X2", ["B", "AP"])]}
    self.assertEqual(destination_stops(cache, {"City Centre"}), (["A"], False))
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_wizard_data -v`
Expected: FAIL with `ImportError` for `destinations`.

- [ ] **Step 3: Implement `Destination`, `destinations`, `destination_stops`**

- [ ] **Step 4: Run to verify they pass**

Run: `python -m unittest tests.test_wizard_data -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add transport_board/wizard/data.py tests/test_wizard_data.py
git commit -m "wizard: destinations as places, and the stops that identify them"
```

### Task 4: Writing config.toml

**Files:**
- Create: `transport_board/wizard/config_file.py`
- Test: `tests/test_wizard_config.py`

**Interfaces:**
- Produces:

```python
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

def render_config(a: Answers) -> str: ...
```

Output keys: `destinations`, `buffer_minutes`, `go_now_minutes = 2`, `stale_after_minutes = 3`, `poll_seconds = 30`, `display`, `bods_api_key` (stripped of surrounding whitespace), `live_window_minutes = 5`, `bods_gtfs_region`, `bus_service_names` (inline table, `{}` when empty; quote keys), `home`, then one `[[feeds]]` with `name = "bus"`, `source = "bus_bods"`, `origin`, `location`, `walk_minutes`. A header comment: written by the wizard, git-ignored, re-run the wizard to change it. A comment beside `origin` with the stop name. Strings via `json.dumps(..., ensure_ascii=False)`, which TOML accepts for basic strings. Comments must not contain unescaped newlines.

- [ ] **Step 1: Write the failing tests**

```python
ANSWERS = Answers(home=(52.0, -1.0), region="east_midlands", stop_id="STOP", stop_name="High Street",
                  stop_location=(52.001, -1.0), destinations=["CC"], service_names={"X1": "express"},
                  walk_minutes=4, buffer_minutes=2, api_key="KEY", display="eink")

def test_config_round_trips_and_builds_a_board(self):
    config = tomllib.loads(render_config(ANSWERS))
    self.assertEqual(config["feeds"], [{"name": "bus", "source": "bus_bods", "origin": "STOP",
                                        "location": [52.001, -1.0], "walk_minutes": 4}])
    self.assertEqual((config["destinations"], config["bods_api_key"], config["bus_service_names"]),
                     (["CC"], "KEY", {"X1": "express"}))
    with tempfile.TemporaryDirectory() as tmp, patch("transport_board.main.walk_minutes", return_value=4):
        build(config | {"display": "console"}, Path(tmp))  # raises if a key is missing or mistyped

def test_awkward_text_round_trips(self):
    a = dataclasses.replace(ANSWERS, stop_name='St. Mary\'s "Gate"\nCafé', api_key="  KEY\n",
                            service_names={'X"1': 'Café "express"'})
    config = tomllib.loads(render_config(a))
    self.assertEqual(config["bods_api_key"], "KEY")
    self.assertEqual(config["bus_service_names"], {'X"1': 'Café "express"'})
```

`build` is `transport_board.main.build`; `walk_minutes` is patched because `home` and `location` are set and the lookup would otherwise hit the network. Building does not fetch anything else (the bus source loads lazily on the first poll).

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_wizard_config -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `Answers` and `render_config`**

- [ ] **Step 4: Run to verify they pass**

Run: `python -m unittest tests.test_wizard_config -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add transport_board/wizard/config_file.py tests/test_wizard_config.py
git commit -m "wizard: write config.toml"
```

### Task 5: The conversation

**Files:**
- Create: `transport_board/wizard/flow.py`, `transport_board/wizard/prompts.py`, `transport_board/wizard/__main__.py`
- Modify: `transport_board/adapters/sources/bus_bods/source.py` (`_download` gains `progress=None`)
- Modify: `requirements.txt` (add `questionary`, `rich`; comment: wizard only)
- Test: `tests/test_wizard_flow.py`

**Interfaces:**
- Consumes: Tasks 1–4; `build_cache` and `_download` from the bus adapter; `walk_minutes` from `adapters/system/walk_time.py`.
- Produces:

```python
# source.py
def _download(region: str, dest: Path, progress: Callable[[int, int | None], None] | None = None) -> None
#   calls progress(bytes_so_far, Content-Length or None) after each chunk

# flow.py
class Prompts(Protocol):
    def say(self, message: str) -> None: ...
    def text(self, message: str, default: str = "") -> str: ...
    def secret(self, message: str) -> str: ...
    def confirm(self, message: str, default: bool) -> bool: ...
    def select(self, message: str, choices: list[tuple[str, T]]) -> T: ...      # (label, value)
    def checkbox(self, message: str, choices: list[tuple[str, T]]) -> list[T]: ...
    def progress(self, message: str) -> ContextManager[Callable[[int, int | None], None]]: ...
    # Any of these raises KeyboardInterrupt when the user cancels.

def run(prompts: Prompts, data_dir: Path, today: date, *,
        geocode=data.geocode, download=_download, walk=walk_minutes) -> bool:
    """True when config.toml was written."""

# prompts.py
class RichPrompts:  # implements Prompts with questionary (questions) and rich (say, progress)
```

`run` follows the spec's flow, steps 1–13, with these pinned details:

- Files: `config.toml`, the cache `timetable_<stop_id>.json` (via `json.dumps(build_cache(...))`), the download at `timetable_download.zip.part`, all in `data_dir`. The `.part` file is deleted in a `finally`.
- Nearby: radius 600, then once 1200; none → say so, return False.
- Destinations: re-ask while none is ticked. If `destination_stops` warns, say: "Some other buses that pass the same stops may appear too."
- Service names: one `text` per distinct service at the chosen stop, default the code; only changed names are kept.
- Walk: `walk(home, stop_location, data_dir / "walk_cache.json")`; default shown is its answer, or 5 if None; re-ask until a whole number from 1 to 60.
- Buffer: whole number 0 to 30, default 2.
- Key: `secret`; empty means none. With an existing config being replaced, first `confirm("Keep the API key you already have?", True)`.
- Write `config.toml` last, after the cache; then `os.chmod(path, 0o600)` (ignore `OSError`, as on Windows).
- `KeyboardInterrupt` anywhere: say "Cancelled, nothing written.", remove anything this run wrote, return False.
- Download failure (`OSError`): say "Couldn't download the timetable: <reason>", return False.

`__main__.py`: `run(RichPrompts(), Path.cwd(), date.today())`, exit status 0 if written, else 1.

- [ ] **Step 1: Write the failing tests**

`ScriptedPrompts(answers: list)` pops one answer per question (a `KeyboardInterrupt` instance in the list is raised instead), records `say` messages, and its `progress` yields a no-op. Stubs: `geocode` returns `[Place("1 High Street, Sometown", 52.001, -0.99, "east_midlands")]` (110 m from STOP); `download` writes the fixture zip from `tests/test_bus_bods.GTFS`; `walk` returns 4.

```python
def test_happy_path_writes_a_working_config(self):
    answers = ["1 High Street", True,          # address, confirm the match
               True,                            # region East Midlands
               "STOP",                          # select stop
               ["Town"],                        # destinations
               "",                              # X1 display name: keep
               "4", "2", " KEY ", "console"]
    self.assertTrue(run(ScriptedPrompts(answers), self.dir, WED, **self.stubs))
    config = tomllib.loads((self.dir / "config.toml").read_text(encoding="utf-8"))
    self.assertEqual((config["feeds"][0]["origin"], config["destinations"], config["bods_api_key"]),
                     ("STOP", ["TOWN"], "KEY"))
    self.assertTrue((self.dir / "timetable_STOP.json").exists())
    self.assertFalse((self.dir / "timetable_download.zip.part").exists())

def test_unknown_address_asks_again(self): ...        # geocode returns [] first, then the place: config written, a "couldn't find" message said
def test_download_failure_writes_nothing(self): ...   # download raises OSError("network down"): False, no files left, message contains "network down"
def test_cancel_writes_nothing(self): ...             # KeyboardInterrupt at the destinations question: False, data_dir empty
def test_existing_config_kept_on_no(self): ...        # config.toml exists; answers [False]: False, file unchanged
def test_replace_keeps_old_key(self): ...             # existing key "OLD"; replace True, keep key True: written key "OLD", no secret asked
def test_no_stops_nearby_gives_up(self): ...          # place far from every fixture stop: False, message says no stops within 1.2 km
```

The happy-path answers list is in the question order above; if `run` asks the same questions in that order, the list is exact. The select/checkbox answers are the *values*, not the labels.

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_wizard_flow -v`
Expected: FAIL with `ModuleNotFoundError` for `transport_board.wizard.flow`.

- [ ] **Step 3: Add `progress` to `_download`; implement `run`, `Prompts`**

- [ ] **Step 4: Run to verify they pass**

Run: `python -m unittest tests.test_wizard_flow -v`
Expected: PASS.

- [ ] **Step 5: Implement `RichPrompts` and `__main__.py`; install and try it**

Run: `python -m pip install questionary rich` then, in a scratch folder, `python -m transport_board.wizard` and cancel at the first question with Ctrl+C.
Expected: the address prompt appears styled; Ctrl+C prints "Cancelled, nothing written." and exits with status 1. Questionary's `ask()` returns None on Ctrl+C: `RichPrompts` turns None into `KeyboardInterrupt`. `progress` uses `rich.progress.Progress` with a download column.

- [ ] **Step 6: Run the suite and commit**

Run: `python -m unittest discover tests`
Expected: all pass.

```bash
git add transport_board tests/test_wizard_flow.py requirements.txt
git commit -m "wizard: the conversation, with questionary and rich"
```

### Task 6: Setup script and guide

**Files:**
- Modify: `deploy/setup.sh`, `README.md`, `config.example.toml`
- Create: `docs/setup-guide.md`

**Interfaces:**
- Consumes: `python -m transport_board.wizard` exit status (Task 5).

- [ ] **Step 1: Update `deploy/setup.sh`**

Apt line gains `python3-rich python3-prompt-toolkit git`. After the existing pip line: `.venv/bin/pip install questionary`. Then, before `chmod 600 config.toml`:

```sh
if [ ! -f config.toml ]; then
    .venv/bin/python -m transport_board.wizard || { echo "Setup stopped: no config.toml was written."; exit 1; }
fi
```

Run: `sh -n deploy/setup.sh && grep -c $'\r' deploy/setup.sh`
Expected: no syntax error; `0`.

- [ ] **Step 2: Write `docs/setup-guide.md`**

Sections 1–11 exactly as listed in the spec's "The setup guide", with step 6 using `https://github.com/AntonyM71/bus-board.git` and step 7 being `sh deploy/setup.sh`. Use the observed facts from the spec's "What is known from real hardware". The panel picture: generate it with `display = "eink_preview"` from the demo config (`config.example.toml`) and save it as `docs/board.png`. Made-up names only.

- [ ] **Step 3: Split the demo from the example, and make both generic**

Today `config.example.toml` doubles as the offline demo (fake sources) and the end-to-end test's input. Once it becomes a real bus example it would need the network, so:

- New `demo.toml`: the current fake-source config (fake rail and fake bus, console display), used by `python -m transport_board.main demo.toml`, the end-to-end test in `tests/test_architecture.py`, and the panel picture.
- `config.example.toml`: bus only (`bus_bods`, placeholder stop `ATCO-CODE`, placeholder destination), rail removed with a comment that it is on hold, a top comment that the wizard writes `config.toml` for you.
- `main.py`: the default config when `config.toml` is missing becomes `demo.toml`.
- `fake.py` demo data: made-up names (`City Centre`, `Airport`, `Riverside`; services `X1`, `X2`; operators `Example Buses`, `Example Rail`), keeping the same mix of on-time, delayed, cancelled, timetable-only and filtered-out rows. Update the end-to-end test's expected strings to match.
- README: the intro no longer names a town; a "Set one up" line links to `docs/setup-guide.md`; the "Setting up the Pi" section is replaced by that link; "Not yet tried on real hardware" is removed; the run instructions use `demo.toml`.

- The same names also appear in `tests/test_board_service.py` (test data), and in comments in `core/domain.py` and `core/ports.py`: replace them with the made-up names. Comment-only edits are the one exception to "core is unchanged".

Run: `git grep -nIiE "long eaton|nottingham|derby|leicester|matlock|newark|indigo|skylink|trentbarton" -- . ':!docs/superpowers' ':!tests/fixtures'`
Expected: no matches. (The fixture is a recorded public response from a city centre and stays as recorded.)

- [ ] **Step 4: Run the suite and commit**

Run: `python -m unittest discover tests`
Expected: all pass.

```bash
git add deploy/setup.sh README.md config.example.toml demo.toml transport_board docs/setup-guide.md docs/board.png tests
git commit -m "Setup guide; setup.sh runs the wizard; generic demo, example and README"
```

### Task 7: Check it for real

**Files:** fixes only, as found.

- [ ] **Step 1: Run the wizard on the PC against real services**

In an empty scratch folder: `python -m transport_board.wizard`, using a public address (a town hall, not the owner's home). Expected: a sensible stop list with services and headsigns; the written config runs with `python -m transport_board.main --once`.

- [ ] **Step 2: The owner follows the guide on a freshly flashed SD card**

Hand over to the owner. Record each place the guide and reality differ, fix the guide, commit.
