# Late Bus Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A late bus is predicted to catch up by the timetable's recorded waiting time at the stops ahead of it, and the e-ink board shows a late row as `16:23 (12 late)`.

**Architecture:** The timetable cache records each path stop's waiting time (`departure_time - arrival_time`). `expected_at_stop` takes that waiting time off a late bus's lateness. The e-ink renderer changes how a late row's time reads, and moves the route-name column right to make room.

**Tech Stack:** Python stdlib (`unittest`), Pillow (already a dependency).

**Spec:** `docs/superpowers/specs/2026-12-09-late-bus-recovery-design.md`

## Global Constraints

- Recorded waiting time only: no fixed per-stop allowance.
- A late bus never becomes early: lateness after catch-up is at least 0.
- Early buses, and buses already past our stop, are unchanged.
- No new dependencies.
- Run tests with `py -3 -m unittest discover tests` (on this machine `python` is not on PATH).

## Review Focus

- A bus standing exactly at an intermediate path stop: that stop's waiting time is not counted (Task 1, `test_bus_at_a_stop_does_not_get_that_stops_wait`).
- Lateness smaller than the waiting time ahead: the bus is predicted on time, not early (Task 1, `test_small_lateness_is_absorbed_not_turned_early`).
- A version-2 cache on disk after upgrading: it is served timetable-only and rebuilt (the existing `test_old_cache_is_served_and_rebuilt` still covers this once the version is 3).
- The longest late text, `(99 late)`, must not run into the route name (Task 2, `test_late_text_clears_route_column`).
- A late row whose expected time is still timetable-only can't happen: `delay_minutes` is 0 without live data, so there is no `*` plus `late` case to test.

---

### Task 1: Late buses catch up by recorded waiting time

**Files:**
- Modify: `transport_board/adapters/sources/bus_bods/timetable.py` (pass 2 reads `arrival_time`; path entries gain a wait; `CACHE_VERSION = 3` moves here)
- Modify: `transport_board/adapters/sources/bus_bods/live.py` (`expected_at_stop`)
- Modify: `transport_board/adapters/sources/bus_bods/source.py` (import `CACHE_VERSION` from `.timetable`; the path conversion in `_live` and the unpacking in `_bbox` take 4-element entries)
- Modify: `docs/adr/0012-bods-timetable-and-live.md`
- Test: `tests/test_bods_live.py`, `tests/test_bus_bods.py`

**Interfaces:**
- Produces: the cache path entry `[lat, lon, "HH:MM:SS" departure, wait_seconds: int]`, with the cache `"version": 3`.
- Produces: `expected_at_stop(path: list[tuple[float, float, datetime, timedelta]], at: int, lat: float, lon: float, recorded_at: datetime) -> datetime | None`. Each path entry is (lat, lon, timetabled departure, waiting time at that stop).

- [ ] **Step 1: Update the fixtures and write the failing tests**

In `tests/test_bods_live.py`, change `PATH` to 4-tuples, all with `timedelta(0)` waits, so the existing tests keep their meaning. Then add:

```python
W = timedelta(minutes=3)
# Same line; STOP (index 1) has 3 minutes' waiting time.
WAIT_AT_STOP = [(52.0, -1.0, T(11, 50), timedelta(0)), (52.0, -0.99, T(12, 10), W), (52.0, -0.98, T(12, 30), timedelta(0))]
# BEFORE, MID (3 min wait), STOP at index 2, TOWN.
WAIT_AT_MID = [(52.0, -1.0, T(11, 50), timedelta(0)), (52.0, -0.99, T(12, 0), W),
               (52.0, -0.98, T(12, 10), timedelta(0)), (52.0, -0.97, T(12, 20), timedelta(0))]

def test_late_bus_catches_up_by_waiting_time_ahead(self):  # 5 late, 3 min wait at our stop
    self.assertNear(expected_at_stop(WAIT_AT_STOP, 1, 52.0, -0.995, T(12, 5)), T(12, 12))

def test_small_lateness_is_absorbed_not_turned_early(self):  # 2 late, 3 min wait
    self.assertNear(expected_at_stop(WAIT_AT_STOP, 1, 52.0, -0.995, T(12, 2)), T(12, 10))

def test_early_bus_ignores_waiting_time(self):  # 5 early
    self.assertNear(expected_at_stop(WAIT_AT_STOP, 1, 52.0, -0.995, T(11, 55)), T(12, 5))

def test_bus_at_a_stop_does_not_get_that_stops_wait(self):  # standing at MID, 5 late
    self.assertNear(expected_at_stop(WAIT_AT_MID, 2, 52.0, -0.99, T(12, 5)), T(12, 15))

def test_waiting_time_between_bus_and_stop_counts(self):  # halfway BEFORE->MID (timetabled 11:55), 5 late
    self.assertNear(expected_at_stop(WAIT_AT_MID, 2, 52.0, -0.995, T(12, 0)), T(12, 12))
```

Add `timedelta` to the `datetime` import.

In `tests/test_bus_bods.py`:
- In the `GTFS` fixture, change the `T_DAY` BEFORE row to `'T_DAY,11:48:00,11:50:00,BEFORE,1,"",0\n'` (2 minutes' wait).
- Rename `test_cache_v2_records_operator_origin_and_path` to `test_cache_v3_records_operator_origin_path_and_waits`, expecting `version == 3` and `path == [[52.0, -1.0, "11:50:00", 120], [52.0, -0.99, "12:10:00", 0], [52.0, -0.98, "12:30:00", 0]]`.
- In `call()`, give each path entry a trailing `0`. In `LiveBusBods.source`, change the default `version=2` to `version=3`.
- Add to `LiveBusBods`:

```python
def test_waiting_time_in_the_cache_reaches_the_estimate(self):
    path = [[52.0, -1.0, "11:50:00", 0], [52.0, -0.99, "12:10:00", 180], [52.0, -0.98, "12:30:00", 0]]
    self.live = [activity(recorded=iso(12, 5), lon=-0.995)]  # 5 late, 3 min wait at STOP
    self.assertNear(self.expected(self.source(at_s(12, 5), calls=[call(path=path)])), at_s(12, 12))
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `py -3 -m unittest tests.test_bods_live tests.test_bus_bods`
Expected: FAIL. The new estimate tests get 12:15 and 12:05-style answers, or a ValueError from unpacking 4-tuples. The cache test sees version 2.

- [ ] **Step 3: Implement**

- `timetable.py`: pass 2 keeps `(stop_sequence, stop_id, departure_time, wait_seconds)`, where wait = `_seconds(departure_time) - _seconds(arrival_time)`, floored at 0 in case the data is bad. Path entries become `[lat, lon, departure, wait]`. Define `CACHE_VERSION = 3` here and use it in the returned dict.
- `source.py`: `from .timetable import CACHE_VERSION, DAYS_AHEAD, build_cache` and delete the local constant. In `_live`: `path = [(lat, lon, start + _hms(t), timedelta(seconds=w)) for lat, lon, t, w in c["path"]]`. In `_bbox`: unpack `for lat, lon, t, _ in c["path"]`. `_bbox` reads `c["path"][c["at"]][2]`, which is still the departure, so it needs no other change.
- `live.py`: alongside `best`, keep the index `i` of the nearest segment and its `f`. Then:

```python
late = recorded_at - best_t
if late > timedelta(0):
    first = i + 1 if f < 1 else i + 2  # a bus standing at a stop has used, or is using, its wait
    late = max(late - sum((p[3] for p in path[first:at + 1]), timedelta(0)), timedelta(0))
return path[at][2] + late
```

  Update the docstring: "assuming a late bus catches up only by the waiting time at the stops still ahead of it, ours included, and never becomes early".
- ADR 0012: replace "and assumes it stays as late as it is now" with "and assumes a late bus catches up only by the timetable's waiting time (departure minus arrival) at the stops still ahead of it, ours included, never becoming early; an early bus stays early".

- [ ] **Step 4: Run the whole suite**

Run: `py -3 -m unittest discover tests`
Expected: all pass, including `test_old_cache_is_served_and_rebuilt` and the architecture check.

- [ ] **Step 5: Commit**

```bash
git add transport_board/adapters/sources/bus_bods tests/test_bods_live.py tests/test_bus_bods.py docs/adr/0012-bods-timetable-and-live.md
git commit -m "Late buses catch up by the timetable's waiting time at stops ahead"
```

---

### Task 2: Late row reads `16:23 (12 late)`

**Files:**
- Modify: `transport_board/adapters/displays/eink.py` (the row drawing in `render`; new module constant `SERVICE_X = 112`)
- Test: `tests/test_eink.py`

**Interfaces:**
- Consumes: `BoardRow.delay_minutes` (unchanged).
- Produces: `eink.SERVICE_X: int`, the x position of the route-name column.

- [ ] **Step 1: Write the failing tests**

Give the `row()` helper a `delay=0` parameter that is passed through to `BoardRow`. Add `"late": snapshot(row(20, RowState.ON_TIME), row(30, RowState.DELAYED, delay=12))` to the `boards` dict in `test_every_state_renders_a_distinct_panel_sized_image`. Add:

```python
def test_late_text_clears_route_column(self):
    from PIL import ImageFont
    from transport_board.adapters.displays.eink import SERVICE_X
    width = ImageFont.load_default(size=16).getlength("16:23 (99 late)")
    self.assertLess(4 + width, SERVICE_X - 2)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `py -3 -m unittest tests.test_eink`
Expected: FAIL with ImportError on `SERVICE_X`.

- [ ] **Step 3: Implement in `eink.py`**

Set `SERVICE_X = 112`, and draw the route name at `SERVICE_X` instead of `78`. The late suffix becomes `f" ({r.delay_minutes} late)"` in place of `f" +{r.delay_minutes}"`.

- [ ] **Step 4: Run the suite and look at the preview**

Run: `py -3 -m unittest discover tests`, then render a late row to a PNG:

```bash
py -3 -c "from tests.test_eink import *; from transport_board.adapters.displays.eink import render; render(snapshot(row(20, RowState.ON_TIME), row(22, RowState.DELAYED, delay=12), row(30, RowState.ON_TIME))).resize((750, 366)).save('C:/Users/anton/AppData/Local/Temp/claude/s/246675742837/scratchpad/late.png')"
```

Expected: all tests pass. In the PNG, `HH:MM (12 late)` is clear of `X1`, and every row's route name lines up.

- [ ] **Step 5: Commit**

```bash
git add transport_board/adapters/displays/eink.py tests/test_eink.py
git commit -m "E-ink: late rows read 16:23 (12 late)"
```
