# Live Bus Times Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give bus rows a live expected time, derived from BODS vehicle positions, so the board stops showing timetable-only (`*`) times for buses that are running.

**Architecture:** The `bus_bods` source becomes a package. The daily timetable cache gains, for each call, the trip's operator, origin and a short "path" of the stops leading to the configured stop. On each poll the source fetches live vehicle positions (SIRI-VM) for a box around those paths, matches each vehicle to a call by operator and origin departure time, projects the vehicle onto the path to find how late it is, and sets `Departure.expected`. The core is unchanged.

**Tech Stack:** Python 3.11+ standard library only (`xml.etree`, `urllib`, `json`, `math`); `unittest`.

**Spec:** No separate spec file. Requirements come from `README.md` (decisions 1, 2, 12) and the project brief's "Bus: Bus Open Data Service" section; the stage-2 design decisions are restated under **Design** below and are binding.

## Design

Facts from the November 2026 spike (real BODS responses), which the design relies on:

- BODS publishes no stop predictions. Its GTFS-RT feed carried vehicle positions only, so SIRI-VM (XML) is used.
- Endpoint: `https://data.bus-data.dft.gov.uk/api/v1/datafeed/?boundingBox={min_lon},{min_lat},{max_lon},{max_lat}&api_key={key}`. A box around a town returned about 25 vehicles in 31 KB.
- Every `VehicleActivity` has `RecordedAtTime`, `MonitoredVehicleJourney/OperatorRef` and `VehicleLocation/{Latitude,Longitude}`. About two thirds also carry `OriginRef` (an ATCO code, the same codes as GTFS `stop_id`) and `OriginAimedDepartureTime` (ISO 8601 with offset).
- Live journey references (`DatedVehicleJourneyRef`, `JourneyCode`) do **not** match GTFS trip ids or `vehicle_journey_code`. `PublishedLineName` does not match GTFS `route_short_name` either (`sky` vs `SN`). So neither is used.
- `OperatorRef` matches GTFS `agency.txt` column `agency_noc`.

Decisions:

1. **Match key:** `(agency_noc, origin departure datetime)`. If the report has `OriginRef`, it must also equal the call's origin stop. A report without `OriginAimedDepartureTime` is not matched. A key shared by two calls is dropped (never guess).
2. **Lateness:** project the vehicle onto the call's path, interpolate the scheduled time at that point, `delay = RecordedAtTime - scheduled_at_point`, `expected = scheduled_at_stop + delay`. Early is allowed. If the vehicle is past the stop this formula gives a time before `RecordedAtTime`, so the core drops the row as departed; no special case.
3. **Path:** the call's stops whose scheduled time is no more than `PATH_MINUTES = 45` before the configured stop, then the configured stop, then the next stop after it (if any). Stored with `at` = index of the configured stop in the path.
4. **Rejects:** vehicle more than `MAX_OFF_ROUTE_M = 300` metres from the path; report older than `MAX_REPORT_AGE = 5 minutes` at poll time.
5. **Failure:** if the live fetch fails or no key is configured, departures are returned timetable-only (as today). The source does not raise for live failures. A change in live status is written once to stderr, as `bus live data unavailable: <reason>` / `bus live data ok`.
6. **Request budget (owner's rule):** BODS publishes no rate limit, so be modest. Fetch live data only while some bus needs it:
   - (a) a timetabled departure whose *scheduled* leave-by time falls in the next `live_window_minutes` (config, default 5). The source does not know walk time or buffer, so `main.py` passes it `live_lead = walk + buffer + live_window` and the source fetches when a departure's scheduled time is within `[now, now + live_lead]`; or
   - (b) a bus already matched live whose last expected time is still ahead. This keeps following a late bus after its scheduled leave-by has passed, which is when live data matters most.

   At most once per `LIVE_MIN_INTERVAL = 60 seconds`, reusing the last response in between. Buses outside these rules show timetable times (`*`).
   Because a late bus can run past its scheduled time, the source returns departures scheduled up to `LATE_GRACE = 30 minutes` ago as well; ones without a live time are dropped by the core as departed, as today. After a failed fetch, wait 1, 2, 4, 8 then 15 minutes (capped) before trying again; a success resets this. Overnight, with no buses due, no requests are made.
7. **Cache version:** the cache JSON gets `"version": 2`. A cache without it is still served (timetable-only) but counts as due for refresh, so a Pi with an old cache keeps working while it rebuilds.

## Global Constraints

- Python 3.11 floor; no new third-party packages (ask the owner before adding any).
- `transport_board/core/` is not modified. `tests/test_architecture.py` must keep passing: adapter files import nothing from `transport_board.adapters` and no `..` relative imports; single-dot imports within the `bus_bods` package are allowed.
- Public repository: no household data in tracked files. Tests use made-up stops and coordinates; the recorded fixture in Task 2 must come from a box around a city centre, not the owner's stop. The API key must never appear in logs, panel text or exception messages.
- Must stay light enough for a Pi Zero 2 W (512 MB): one small HTTP request per poll, no full-feed downloads for live data.
- Test command for the whole suite: `python -m unittest discover tests`.

## Review Focus

1. **The Pi already has a version-1 cache.** After upgrading, the board must keep showing timetable times while version 2 builds in the background, not go blank. (Task 4, `test_old_cache_is_served_and_rebuilt`.)
2. **Live feed down or the key rejected (HTTP 403).** Rows must still show, timetable-only, and the key must not appear in anything printed. (Task 4, `test_live_failure_falls_back_without_leaking_key`.)
3. **Bus already past the stop.** The row must disappear, not hold a stale future time. (Task 3, `test_vehicle_past_stop_gives_time_before_report`.)
4. **Report missing origin time, or two calls sharing a key.** The row stays timetable-only rather than taking another bus's lateness. (Task 4, `test_unmatchable_reports_are_ignored`.)
5. **A vehicle whose GPS stopped updating.** A report older than 5 minutes is ignored. (Task 4, `test_old_report_is_ignored`.)

---

### Task 1: Package the source and extend the cache to version 2

**Files:**
- Create: `transport_board/adapters/sources/bus_bods/__init__.py`, `timetable.py`, `source.py`
- Delete: `transport_board/adapters/sources/bus_bods.py` (its code moves; `build_cache` and helpers to `timetable.py`, the class to `source.py`)
- Modify: `transport_board/main.py` (class rename), `tests/test_bus_bods.py`

**Interfaces:**
- Produces: `bus_bods/__init__.py` exports `BodsSource` and `build_cache`. `BodsTimetableSource` is renamed `BodsSource` (update `main.py` and tests).
- Produces: `build_cache(gtfs_zip: Path, stop_id: str, today: date) -> dict` now returns `{"version": 2, "built": ..., "stop": ..., "calls": [...]}` where each call additionally has `"noc": str` (`agency_noc`), `"origin": str` (stop_id of the trip's lowest `stop_sequence`), `"origin_time": "HH:MM:SS"`, `"path": [[lat: float, lon: float, "HH:MM:SS"], ...]`, `"at": int`. Coordinates come from `stops.txt` (`stop_lat`, `stop_lon`).

- [ ] **Step 1: Do the move and rename only; run the existing tests**

Run: `python -m unittest discover tests`
Expected: all pass (23), with tests importing `from transport_board.adapters.sources.bus_bods import BodsSource, build_cache`.

- [ ] **Step 2: Extend the test GTFS fixture and write the failing test**

In `tests/test_bus_bods.py`: add `agency_noc` to `agency.txt` (`A1,"Example Buses",EXBU`); add `stops.txt` with `stop_id,stop_lat,stop_lon` rows `FAR,52.0,-1.03`, `BEFORE,52.0,-1.0`, `STOP,52.0,-0.99`, `TOWN,52.0,-0.98`, `DEPOT,52.1,-0.98`, `NOT_STOP,53.0,-1.0`; prepend to `T_DAY` a row `T_DAY,11:00:00,11:00:00,FAR,0,"",0` and renumber its other rows 1–3.

```python
def test_cache_v2_records_operator_origin_and_path(self):
    cache = build_cache(self.zip, "STOP", WED)
    self.assertEqual(cache["version"], 2)
    day = {c["time"]: c for c in cache["calls"]}["12:10:00"]
    self.assertEqual((day["noc"], day["origin"], day["origin_time"]), ("EXBU", "FAR", "11:00:00"))
    # FAR is 70 min before the stop: outside the 45-minute path window.
    self.assertEqual(day["path"], [[52.0, -1.0, "11:50:00"], [52.0, -0.99, "12:10:00"], [52.0, -0.98, "12:30:00"]])
    self.assertEqual(day["at"], 1)
```

- [ ] **Step 3: Run it to verify it fails**

Run: `python -m unittest tests.test_bus_bods -v`
Expected: FAIL with `KeyError: 'version'`.

- [ ] **Step 4: Implement in `timetable.py`**

Pass 2 over `stop_times.txt` already reads every row of the wanted trips; collect `(stop_sequence, stop_id, departure_time)` per trip from it and derive origin, path and `calls_at` from that list. Read `stops.txt` once for the coordinates of path stops only. Add `PATH_MINUTES = 45`.

- [ ] **Step 5: Run the suite**

Run: `python -m unittest discover tests`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add -A transport_board/adapters/sources tests/test_bus_bods.py transport_board/main.py
git commit -m "bus_bods: package the source; cache v2 with operator, origin and path"
```

### Task 2: Parse SIRI-VM vehicle reports

**Files:**
- Create: `transport_board/adapters/sources/bus_bods/live.py`, `tests/test_bods_live.py`, `tests/fixtures/sirivm_sample.xml`

**Interfaces:**
- Produces, in `live.py`:

```python
@dataclass(frozen=True)
class VehicleReport:
    noc: str
    origin_ref: str | None
    origin_aimed: datetime | None  # timezone-aware
    recorded_at: datetime           # timezone-aware
    lat: float
    lon: float

def parse_siri_vm(xml: bytes) -> list[VehicleReport]: ...
```

Namespace `http://www.siri.org.uk/siri`. A `VehicleActivity` missing `RecordedAtTime`, `OperatorRef`, `Latitude` or `Longitude` is skipped.

- [ ] **Step 1: Record a real sample for the contract test**

With a BODS key in hand, save one response for a box around Nottingham city centre (not the owner's stop):

```
python -c "import urllib.request,sys; sys.stdout.buffer.write(urllib.request.urlopen('https://data.bus-data.dft.gov.uk/api/v1/datafeed/?boundingBox=-1.16,52.94,-1.13,52.96&api_key=' + input('key: ')).read())" > tests/fixtures/sirivm_sample.xml
```

Check the file does not contain the key: `git grep -c <first 8 chars of key> tests/fixtures` prints nothing.

- [ ] **Step 2: Write the failing tests**

In `tests/test_bods_live.py`, a helper `siri(*activities: str) -> bytes` wraps `VehicleActivity` XML fragments in `<Siri xmlns="http://www.siri.org.uk/siri"><ServiceDelivery><VehicleMonitoringDelivery>…`. Tests:

```python
def test_parses_a_full_report(self):
    (r,) = parse_siri_vm(siri(activity(noc="EXBU", origin_ref="FAR", origin_aimed="2026-11-11T11:00:00+00:00",
                                       recorded="2026-11-11T12:05:00+00:00", lat=52.0, lon=-0.995)))
    self.assertEqual((r.noc, r.origin_ref, r.lat, r.lon), ("EXBU", "FAR", 52.0, -0.995))
    self.assertEqual(r.origin_aimed, datetime(2026, 11, 11, 11, 0, tzinfo=timezone.utc))
    self.assertEqual(r.recorded_at, datetime(2026, 11, 11, 12, 5, tzinfo=timezone.utc))

def test_missing_origin_fields_are_none(self):
    (r,) = parse_siri_vm(siri(activity(origin_ref=None, origin_aimed=None)))
    self.assertEqual((r.origin_ref, r.origin_aimed), (None, None))

def test_activity_without_location_is_skipped(self):
    self.assertEqual(parse_siri_vm(siri(activity(lat=None))), [])

def test_recorded_sample_parses(self):
    reports = parse_siri_vm((Path(__file__).parent / "fixtures" / "sirivm_sample.xml").read_bytes())
    self.assertTrue(reports)
    for r in reports:
        self.assertIsNotNone(r.recorded_at.tzinfo)
        self.assertTrue(49 < r.lat < 61 and -8 < r.lon < 2)
```

`activity(...)` builds one `VehicleActivity` fragment with sensible defaults; a `None` argument omits that element.

- [ ] **Step 3: Run to verify they fail**

Run: `python -m unittest tests.test_bods_live -v`
Expected: FAIL with `ImportError`.

- [ ] **Step 4: Implement `VehicleReport` and `parse_siri_vm` in `live.py`**

Times via `datetime.fromisoformat`.

- [ ] **Step 5: Run to verify they pass**

Run: `python -m unittest tests.test_bods_live -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add transport_board/adapters/sources/bus_bods/live.py tests/test_bods_live.py tests/fixtures/sirivm_sample.xml
git commit -m "bus_bods: parse SIRI-VM vehicle reports"
```

### Task 3: Estimate expected time at the stop from a position

**Files:**
- Modify: `transport_board/adapters/sources/bus_bods/live.py`
- Test: `tests/test_bods_live.py`

**Interfaces:**
- Produces:

```python
MAX_OFF_ROUTE_M = 300

def expected_at_stop(path: list[tuple[float, float, datetime]], at: int,
                     lat: float, lon: float, recorded_at: datetime) -> datetime | None:
    """None if the position is more than MAX_OFF_ROUTE_M from every path segment."""
```

- [ ] **Step 1: Write the failing tests**

```python
T = lambda h, m: datetime(2026, 11, 11, h, m, tzinfo=timezone.utc)
PATH = [(52.0, -1.0, T(11, 50)), (52.0, -0.99, T(12, 10)), (52.0, -0.98, T(12, 30))]

def test_late_vehicle_halfway_to_stop(self):
    self.assertEqual(expected_at_stop(PATH, 1, 52.0, -0.995, T(12, 5)), T(12, 15))

def test_on_time_at_first_path_stop(self):
    self.assertEqual(expected_at_stop(PATH, 1, 52.0, -1.0, T(11, 50)), T(12, 10))

def test_early_vehicle_gives_earlier_time(self):
    self.assertEqual(expected_at_stop(PATH, 1, 52.0, -0.995, T(11, 55)), T(12, 5))

def test_vehicle_past_stop_gives_time_before_report(self):
    self.assertLess(expected_at_stop(PATH, 1, 52.0, -0.985, T(12, 25)), T(12, 25))

def test_off_route_vehicle_is_rejected(self):
    self.assertIsNone(expected_at_stop(PATH, 1, 52.0036, -0.995, T(12, 5)))  # about 400 m north

def test_vehicle_before_path_start_is_rejected(self):
    self.assertIsNone(expected_at_stop(PATH, 1, 52.0, -1.03, T(11, 30)))  # about 2 km west
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_bods_live -v`
Expected: FAIL with `ImportError` for `expected_at_stop`.

- [ ] **Step 3: Implement `expected_at_stop`**

Flat-earth metres around the vehicle: `x = (lon - lon0) * cos(radians(lat0)) * 111320`, `y = (lat - lat0) * 110540`. Project onto each segment, clamp the fraction to [0, 1], keep the nearest; interpolate the scheduled time along it. Then apply the Design formula.

- [ ] **Step 4: Run to verify they pass**

Run: `python -m unittest tests.test_bods_live -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add transport_board/adapters/sources/bus_bods/live.py tests/test_bods_live.py
git commit -m "bus_bods: estimate expected time at the stop from a vehicle position"
```

### Task 4: Use live positions in the source

**Files:**
- Modify: `transport_board/adapters/sources/bus_bods/source.py`, `transport_board/main.py`, `config.example.toml`, `README.md`
- Test: `tests/test_bus_bods.py`

**Interfaces:**
- Consumes: `parse_siri_vm`, `VehicleReport`, `expected_at_stop` (Tasks 2–3); cache v2 fields (Task 1).
- Produces: `BodsSource(clock, region, data_dir, download=_download, names=None, api_key: str | None = None, fetch_live=_fetch_siri)` where `fetch_live(bbox: tuple[float, float, float, float], api_key: str) -> bytes` and bbox is `(min_lon, min_lat, max_lon, max_lat)`: all path points of the cache plus a 0.01° margin, computed when a cache is loaded. Also `live_lead: timedelta = timedelta(minutes=20)` as a constructor argument. Constants `MAX_REPORT_AGE = timedelta(minutes=5)`, `LATE_GRACE = timedelta(minutes=30)`, `LIVE_MIN_INTERVAL = timedelta(seconds=60)`, `LIVE_BACKOFF_MAX = timedelta(minutes=15)`. `main.py` passes `api_key=config.get("bods_api_key") or None` and `live_lead = walk + buffer + live_window_minutes` for that feed (so the source is built after the walk time is known); `live_window_minutes` defaults to 5.

- [ ] **Step 1: Write the failing tests**

These tests write a v2 cache JSON straight into the temp folder (helper `write_cache(calls, version=2)` with `built` = the clock's date), so no GTFS download runs. A standard call: `time "12:10:00"`, every date in the week, `noc "EXBU"`, `origin "FAR"`, `origin_time "11:00:00"`, the `PATH` points from Task 3 as `"HH:MM:SS"` strings, `at 1`, `calls_at ["TOWN"]`. Clock at `12:05` on 11 Nov. `fetch_live` is a stub returning `siri(...)` from `tests/test_bods_live.py` and recording its calls.

```python
def test_matched_vehicle_sets_expected(self):
    # vehicle halfway BEFORE->STOP at 12:05, origin aimed 11:00
    (d,) = source(live=[activity(noc="EXBU", origin_ref="FAR", origin_aimed=at_iso(11, 0), recorded=at_iso(12, 5),
                                 lat=52.0, lon=-0.995)]).get_departures("STOP")
    self.assertEqual(d.expected, at(11, 12, 15))

def test_no_key_never_fetches(self): ...            # api_key=None: fetch stub not called, expected is None

def test_live_failure_falls_back_without_leaking_key(self):
    # fetch stub raises OSError("HTTP Error 403: Forbidden"); api_key="SECRETKEY"
    # -> one departure, expected None; captured stderr contains "bus live data unavailable"
    #    and not "SECRETKEY"; a second poll prints nothing new.

def test_old_report_is_ignored(self): ...           # recorded 11:59 (6 min old) -> expected None

def test_unmatchable_reports_are_ignored(self): ...
    # (a) origin_aimed omitted -> None; (b) OriginRef "ELSEWHERE" -> None;
    # (c) two calls with the same noc and origin_time -> both None

def test_requests_are_rationed(self):
    # live_lead = 18 min (walk 11 + buffer 2 + window 5); departure at 12:10.
    # clock 11:50 (due in 20 min) -> no fetch; 11:52 -> fetch;
    # three polls 20 s apart -> one fetch; clock +60 s -> a second fetch.

def test_late_bus_is_followed_after_its_scheduled_time(self):
    # 12:10 departure matched at 12:05 as 12:15 (Task 3 example). At 12:12 its scheduled
    # time has passed and nothing else is due, but it is still fetched and returned
    # with expected 12:15. Once its expected time has passed, fetching stops.

def test_failed_fetch_backs_off(self):
    # fetch fails at 12:05 -> polls at 12:05:30 and 12:05:50 do not fetch; the poll at 12:06 does;
    # it fails again -> next attempt not before 12:08; then succeeds -> back to every 60 s.

def test_old_cache_is_served_and_rebuilt(self):
    # write_cache(..., version=None) with no path fields: get_departures returns the
    # timetable departure (expected None), and a background download was started.
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m unittest tests.test_bus_bods -v`
Expected: the new tests FAIL (`TypeError` on `api_key`).

- [ ] **Step 3: Implement in `source.py`**

After building timetable departures as today, if there is a key, the cache has paths and Design decision 6 allows a request: fetch (else reuse the last parsed reports), parse, drop reports older than `MAX_REPORT_AGE`, build `{(noc, origin datetime): call}` for the departures being returned (drop duplicate keys), match per Design decision 1, set `expected` via `expected_at_stop`. Path and origin times resolve on the same service day as the call's scheduled time. Catch any exception from fetch or parse; print status changes to stderr per Design decision 5 using `str(e)` only. Treat a cache whose `version` is not 2 as due for refresh (Design decision 7). `_fetch_siri` uses a 15 s timeout and the `User-Agent: transport-board` header.

- [ ] **Step 4: Wire up, document, run the suite**

`main.py`: pass `api_key`. `config.example.toml`: comment on `bods_api_key` becomes `# live bus positions; leave empty for timetable times only`, and add `live_window_minutes = 5  # fetch live data for buses whose leave-by is this close`. `README.md`: extend decision 12 with one paragraph on the matching rule and the 300 m / 5 min rejects; remove "Live bus lateness" from "Not built yet".

Run: `python -m unittest discover tests`
Expected: all pass, including `test_architecture`.

- [ ] **Step 5: Commit**

```bash
git add -A transport_board tests config.example.toml README.md
git commit -m "bus_bods: live expected times from BODS vehicle positions"
```

### Task 5: Check against reality

**Files:** none.

- [ ] **Step 1: Run on the PC against the live feed**

Run: `python -m transport_board.main --once` (with the owner's `config.toml`, display `console`) during the day.
Expected: some bus rows without "timetable only"; no `bus live data unavailable` line.

- [ ] **Step 2: Compare with bustimes.org**

Open the bustimes.org page for the configured stop at the same moment. For buses due in the next 20 minutes, the board's time should be within 2 minutes of bustimes.org's expected time. Record any that are not, with both times, for the owner.

- [ ] **Step 3: Deploy to the Pi**

From the PC: `scp -r transport_board <user>@<pi-host>:bus-board/` then `ssh <user>@<pi-host> sudo systemctl restart bus-board` (the owner's username and hostname are in their own notes, not this repo).
Expected: the panel keeps showing times throughout (the old cache is served while v2 builds, about 10 minutes); afterwards live rows lose the `*`. `journalctl -u bus-board` shows no `unavailable` line.
