# Late buses: catch-up at timing points, and a clearer late row

## Why

At 16:01 the board showed `16:23 +12  Indigo  8 min`. That row was the 16:11 running 12 minutes late, but it read as a 16:23 bus that would come at 16:35. Separately, the estimate assumes a late bus stays exactly as late as it is now. Real timetables build in waiting time at timing points, and a late bus uses it to catch up. Overstating lateness is the risky error: you leave too late and miss the bus.

## Goals

- Assume a late bus makes each stop as short as possible. It catches up by the timetable's recorded waiting time at the stops still ahead of it, but never by more than its lateness, so it never becomes early.
- Show a late row as `16:23 (12 late)`: the expected time first, then how late the bus is.

## Non-goals

- Buses never drive faster than the timetable, so no catch-up while driving.
- No fixed per-stop allowance for trips with no recorded waiting time. Add one only if a bus is seen catching up more than predicted.
- Early buses: no change. An early bus is still assumed to stay early, so you arrive a little early and never miss it.
- Leave-by: no change. It already uses the expected time, so it picks up the new estimate by itself.
- The headline, `for the 16:16 skylink`, and the console display stay as they are.

## Evidence

The East Midlands GTFS has `arrival_time` and `departure_time` per stop, plus a `timepoint` column. Of the 2,043 trips serving our stop, 1,389 (68%) have waiting time recorded within the 45 minutes of route before it. It is mostly 1–2, 5–6 or 8 minutes, and up to 12. The other 654 trips have none, so they keep today's behaviour.

## Approaches

1. **Recorded waiting time only (chosen).** Uses only real data, with no guessed numbers.
2. Recorded waiting time plus a fixed allowance per stop. Rejected for now: the allowance is a guess, and a guess that's too big makes people miss buses.

## Design

- **Cache** (`timetable.py`): add each path stop's waiting time (`departure_time - arrival_time`, in seconds) as a fourth field. Bump `CACHE_VERSION` to 3. The board serves the old cache, timetable-only, while it downloads the new one, as it already does for an outdated cache.
- **Estimate** (`live.py`, `expected_at_stop`): lateness = `recorded_at` minus the timetabled time at the bus's position, as now. The bus's position is timed against the next stop's arrival time (departure minus wait). If lateness > 0, subtract the waiting time at the path stops from the next one up to and including our own stop, and never go below 0. A bus standing at a stop is timed against its arrival there, so time it has already spent waiting counts as lateness, and that stop's wait comes off. (This replaces an earlier rule, that a bus standing at a stop got no catch-up for it. The final review found that timing against departures counted part of each wait twice.) Early buses, and buses already past our stop, are unchanged.
- **Display** (`eink.py`): a late row's time reads `16:23 (12 late)`. The route name moves from x=78 to about x=112. At 16 px, `16:23 (12 late)` is 102 px wide, and Indigo and skylink (about 49 px each) still fit before the minutes column.
- **ADR 0012**: replace "assumes it stays as late as it is now" with the catch-up rule.

## Checks

- `test_bods_live.py`: a late bus with waiting time ahead catches up by that waiting time; a bus that is less late than the waiting time ahead is predicted on time, not early; an early bus is unchanged.
- `test_eink.py`: a late row renders `(N late)` with the route name clear of it.

## Left to the builder

The exact x position for the route name, checked against the eink PNG preview.
