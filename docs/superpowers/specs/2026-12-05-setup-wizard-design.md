# Setup wizard and setup guide: design

## Intent

The repository is public. Someone who finds it on GitHub should be able to go from parts on the desk to a working board without reading the code, editing TOML by hand, or hunting for stop codes. The audience is comfortable with a command line and with flashing an SD card; they have never seen this project.

Today the hard part of setting up is `config.toml`: stop codes (`origin`, `destinations`), stop coordinates, the timetable region, and friendly service names all had to be dug out of government datasets with one-off scripts.

## Goals

1. **A setup guide** that takes a newcomer from buying parts to a board running on boot.
2. **A setup wizard**, `python -m transport_board.wizard`, run on the Pi over SSH (started for them by `deploy/setup.sh` when there is no `config.toml`), that asks plain questions and writes a working `config.toml`:
   - finds the home from an address or postcode;
   - lists nearby bus stops by name, with the services that call there and where they go;
   - lets the user pick their stop and the places that count as "into town";
   - works out the walk time;
   - takes the BODS API key (optional) and the display type;
   - leaves the board ready to start immediately (the timetable cache built).

## Non-goals

- Rail. The rail adapter is on hold; the wizard sets up one bus feed only.
- Places outside England. BODS covers England only; the guide says so up front and the wizard stops with a clear message if the address is elsewhere.
- More than one bus stop per board. The config format allows several feeds, but the wizard sets up one.
- A graphical or web interface. It is a terminal program.
- Other displays than the Waveshare 2.13" V4 and the console.

## Anti-goals (would make it a failure even if it works)

- A wizard that needs the user to know a stop code, ATCO code, NOC or region slug.
- Personal data in the repository: the guide and code use made-up or generic examples, never the owner's stop, address or key.
- Silently overwriting an existing `config.toml`.
- Dependencies beyond those the owner approved: `questionary` and `rich` for the wizard only (approved 5 Dec 2026). Anything else needs the owner's say-so.

## Constraints

- Python 3.11+. The board itself stays standard library plus the e-ink packages; the wizard also uses `questionary` (prompts: arrow-key lists, tick boxes, text and yes/no with defaults) and `rich` (download progress bar, tables, colour). On the Pi, `rich` and `prompt_toolkit` come from apt (`python3-rich`, `python3-prompt-toolkit`) and `questionary` from pip into the existing `--system-site-packages` venv. Runs on a Pi Zero 2 W (512 MB RAM, slow cores), so the 200 MB timetable is streamed, never loaded whole.
- The wizard reuses the existing timetable code (`transport_board/adapters/sources/bus_bods/timetable.py`, `build_cache`), and writes the cache file in the location and format `BodsSource` already reads (`timetable_<stop>.json` next to `config.toml`, cache version 2).
- Online services, all free and keyless:
  - OpenStreetMap Nominatim for the address (usage policy: at most 1 request a second, an identifying `User-Agent`). Its `addressdetails=1` response includes `state_district` (for example `East Midlands`) and `country_code`.
  - routing.openstreetmap.de (OSRM, foot profile) for the walk, via the existing `walk_time.walk_minutes`.
  - The BODS regional GTFS download, `https://data.bus-data.dft.gov.uk/timetable/download/gtfs-file/<region>/`, no key needed. Confirmed region names: `north_east`, `north_west`, `yorkshire`, `east_midlands`, `west_midlands`, `east_anglia`, `south_east`, `south_west`, `london` (and `national`, not offered).
- The wizard must tell the user before sending their address to OpenStreetMap.
- Architecture rules stand (`tests/test_architecture.py`): the wizard lives outside `core/`. It is a composition-root-level tool like `main.py`, so it may import adapters.

## Approaches considered

Prompt libraries (owner's choice: `questionary` + `rich`). Plain `input()` was the first draft; `textual` (full-screen app) is heavier than a one-off setup needs; `InquirerPy` is less actively maintained; `click`/`typer` handle arguments, which the wizard barely has.

Finding stops:

How the wizard finds nearby stops:

- **A. From the bus timetable (chosen).** Download the region's GTFS, list the nearest stops from `stops.txt`, and scan `stop_times.txt` for what calls at each. One source, only stops with real services, and the destination step needs this data anyway; the board then reuses the download. Cost: a few minutes' wait on a Pi Zero, and the region must be known first (taken from Nominatim's `state_district`, confirmed by the user).
- **B. From OpenStreetMap bus stops (Overpass).** Fast and needs no region, but gives names only, can miss or misname stops, and the timetable is still needed for destinations.
- **C. From NaPTAN.** Official, but split by council area (the wizard would have to map address to council), and knows nothing about services; the timetable is still needed.

The owner chose A because only the timetable knows where the buses go, which is the step that matters most.

## The wizard: flow

The owner agreed the overall flow (address in, list of stop names out, pick destinations as places). The details below are my proposals unless marked otherwise.

1. **Existing config.** If `config.toml` exists, say so and ask whether to replace it. Default no. If replacing, offer to keep the existing API key.
2. **Address.** "Your address or postcode (sent to OpenStreetMap to find nearby stops)". Show the matched place in full and ask to confirm; if several matches, list up to five to choose from; if none or outside England, say so and ask again.
3. **Region.** Map `state_district` to a BODS region (`East of England` → `east_anglia`, `Yorkshire and the Humber` → `yorkshire`, `London`/`Greater London` → `london`, others by lower-casing with underscores). Show it and ask to confirm; on no, or if unmapped, list the nine regions to choose from.
4. **Timetable download.** Download the region's GTFS with a progress line (MB so far / total). Kept as a temporary file next to `config.toml` until the wizard ends, then deleted.
5. **Nearby stops.** From `stops.txt`, the stops within 600 m of the home (straight line), nearest first; keep at most 8. One pass over `stop_times.txt` collects, for each of those stops, the trips that pick up there (`pickup_type` not `1`). Drop stops with no services on any day in the coming week. If none are left within 600 m, widen to 1,200 m once, then give up with a message.
6. **Stop list.** An arrow-key list, one line per stop: name, distance, and its services with headsigns, for example
   `High Street   120 m   X1, X2 → City Centre`.
   Two stops with the same name (opposite sides of a road) are told apart by their headsigns.
7. **Destinations.** For the chosen stop, list each distinct headsign with its services and how many departures a day, for example `City Centre   X1, X2   160 a day`, as tick boxes (Space to tick, Enter to finish; at least one).

   **Turning places into stop codes (my call).** The board shows a bus if any stop it calls at after the user's stop is in `destinations`. Using each picked trip's final stop would let other buses in (a route that passes through the same bus station, a different service ending there) and miss short trips. Instead the wizard picks *distinguishing stops*: stops called at, after the user's stop, by picked trips and by no unpicked trip from that stop in the coming week. It chooses a small set of them that covers every picked trip (greedy: the stop covering the most uncovered picked trips first). A picked trip with no distinguishing stop gets its final stop added, and the wizard warns that some other buses may appear too. This keeps the config format and the core unchanged.
8. **Service names.** For each service at the chosen stop whose code looks terse, offer a display name: `X1: name to show on the board [X1]`. Empty keeps the code. Stored in `bus_service_names`.
9. **Walk time.** Route home → stop with the existing `walk_minutes` helper; show "about N minutes" and let the user accept or type a number. Store `home` and the feed's `location` (so the board can re-route if either changes) plus `walk_minutes` as the fallback.
10. **Buffer.** "Minutes to spare at the stop [2]".
11. **API key.** Explain in one line that it gives live times and is free at the BODS site; paste it or press Enter to skip (timetable times only). Not echoed back in full afterwards.
12. **Display.** `eink` (Waveshare 2.13" HAT) or `console`. Default `eink`.
13. **Write.** Write `config.toml` (other settings at the existing defaults: go-now 2, stale 3, poll 30, live window 5), permissions 600. Build the timetable cache with `build_cache` from the downloaded zip, then delete the zip. Print a short summary and the next command (`sh deploy/setup.sh`).

Every question has a default shown in brackets. Ctrl+C at any point exits without writing anything.

## The wizard: structure (my proposal)

- `transport_board/wizard.py`: the conversation (prompts, printing, writing the file). It asks through a small prompt interface (`text`, `confirm`, `select`, `checkbox`, plus a progress callback for the download) implemented with `questionary` and `rich`; tests pass a scripted implementation instead, so no test needs a terminal.
- The data work as plain functions with no input/output, so they are unit-testable with the made-up GTFS feed the tests already use:
  - `geocode(query) -> list[Place]` (Nominatim);
  - `region_for(state_district) -> str | None`;
  - `nearby_stops(gtfs_zip, lat, lon, radius_m) -> list[NearbyStop]` with each stop's services and headsigns;
  - `destinations_at(gtfs_zip, stop_id) -> list[Destination]` (headsign, services, departures a day, final stop ids).
  These could sit in `wizard.py` or a small module beside it; builder's call.
- Writing the TOML: the standard library reads TOML but does not write it. The config is flat and simple, so the wizard writes it from a template string with values escaped; a test reads it back with `tomllib` to prove it parses and round-trips.

## The setup guide (my proposal for contents)

A new `docs/setup-guide.md`, linked from the top of `README.md`, replacing the README's current "Setting up the Pi" section.

1. **What it does and where it works.** One paragraph and a picture of the panel (the PNG preview), plus "buses in England only".
2. **What you need.** Raspberry Pi Zero 2 W with a soldered GPIO header (the "WH" version, or solder one); Waveshare 2.13" e-Paper HAT V4 (250×122, black and white); microSD card (8 GB or more); 5 V micro-USB power supply; a computer with an SD card slot.
3. **Get a BODS API key (optional, for live times).** Register at the BODS site; approval notes.
4. **Flash the card.** Raspberry Pi Imager: device Zero 2 W, Raspberry Pi OS Lite (64-bit), customisation (hostname, user, Wi-Fi, timezone `Europe/London`, SSH on the Services tab). 2.4 GHz Wi-Fi note.
5. **First boot and SSH.** Fit the HAT, power on, wait up to 10 minutes on first boot; `ssh <user>@<hostname>.local`. Troubleshooting: "Connection refused" (still booting, or SSH not enabled: the empty `ssh` file fix); "could not resolve hostname".
6. **Get the code.** `sudo apt install -y git`, `git clone https://github.com/AntonyM71/bus-board.git`, `cd bus-board`.
7. **Install, configure and start.** `sh deploy/setup.sh`: it installs the packages, starts the wizard because there is no `config.toml` yet (what each question means, how long the download takes), then starts the board. What the panel shows first.
8. **Changing settings later.** Re-run the wizard with `.venv/bin/python -m transport_board.wizard`, then `sudo systemctl restart bus-board`.
9. **Checking it works.** `journalctl -u bus-board -f`, the log lines and what they mean (`bus live data ok`, `bus live data unavailable: …`, `bus: …`); the clock in the panel's corner shows whether it is running.
10. **Updating.** `git pull` then `sudo systemctl restart bus-board`.
11. **Troubleshooting.** Blank or "No buses" panel during the first timetable build; panel upside down (`eink_rotate`); ghosting (`eink_full_refresh_every`); changing settings by re-running the wizard or editing `config.toml`.

`deploy/setup.sh` gains: `python3-rich` and `python3-prompt-toolkit` in its apt line, `questionary` in its pip line, and, after the venv exists and before the service is installed, running the wizard if `config.toml` is missing (stopping if the wizard is cancelled).

**What is known from real hardware.** The owner's board runs on a Pi Zero 2 W with the Waveshare 2.13" V4 HAT, set up with exactly steps 4 to 9 (with `scp` in place of `git clone`). Observed: first boot took several minutes before SSH answered, and "Connection refused" meant still booting; the 210 MB East Midlands download took about a minute and the stop extraction about 10 minutes, while the panel showed "No buses"; the panel orientation was correct with the default setting; the log lines are as listed in step 9. The README's "Not yet tried on real hardware" line is out of date and is removed.

**Checking the guide (my call).** The plan ends with the owner following the guide from a freshly flashed SD card, and a pass to fix whatever differs.

**Generic README and example config (my call).** The project should read as anyone's, not the owner's. The README intro stops naming the owner's town, and `config.example.toml` becomes a neutral bus-only example (`bus_bods`, placeholder stop, a note that rail is on hold), with a line pointing to the wizard. The owner's own `config.toml` is untouched.

## Testing

- Unit tests for each data function against the made-up GTFS feed in `tests/test_bus_bods.py` (extended if needed with a second stop near the first and a second headsign).
- A wizard conversation test: scripted answers fed through the scripted prompt interface, network calls stubbed, asserting the written `config.toml` parses with `tomllib`, has the expected values, and that `main.build` accepts it.
- Tests for the guarded cases: existing config kept on "no"; address outside England; no stops nearby; Ctrl+C writes nothing.
- No test touches the network.

## Left to the builder

- Exact prompt wording, within the flow above.
- Module layout of the data functions.
- How the download progress line is drawn.
- Whether the TOML template lives in `wizard.py` or a separate file.
