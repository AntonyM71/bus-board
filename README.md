# Transport departure board

Live bus departures with a leave-by time for each, on a small e-ink panel.

Set one up: see [docs/setup-guide.md](docs/setup-guide.md).

## Run

Needs Python 3.11+. The board with the console display needs nothing else; the e-ink display and the
setup wizard need `requirements.txt`.

    python -m transport_board.main demo.toml          # demo board from fake data, refreshing
    python -m transport_board.main demo.toml --once   # print one board and exit
    python -m unittest discover tests         # tests, including the import-rule check

The setup wizard writes `config.toml` for your own stop; `config.example.toml` shows what it holds.

## Layout

    transport_board/
      core/        domain.py, ports.py, board_service.py   (pure logic)
      adapters/    sources/, displays/, system/            (one file per adapter)
      main.py      composition root: the only place adapters are named
    tests/

## Architectural decisions

1. **Ports and adapters.** `core/` imports only itself and five pure stdlib
   modules; adapters import `core/` and never each other.
   `tests/test_architecture.py` enforces both.
2. **Few third-party dependencies, at the edges only.** Config is TOML
   (`tomllib`), tests are `unittest`, the import check is a 20-line `ast` scan.
   The core and the bus source use the standard library alone; the e-ink
   display needs Pillow and the panel driver, and the setup wizard's terminal
   side needs questionary and rich. Add one only when a real adapter needs it.
3. **Ports are `typing.Protocol`s.** Adapters need no base class; a class with
   the right method is an adapter.
4. **The snapshot is frozen dataclasses.** Displays get `BoardSnapshot` and
   nothing else. Rows carry a semantic `RowState`, never colours or wording.
5. **One primary state per row, plus facts.** Precedence is CANCELLED, MISSED,
   GO_NOW, SCHEDULED_ONLY, DELAYED, ON_TIME. `delay_minutes` and `live` sit
   beside the state, so a display can show "go now" and "4 late" together.
6. **`Departure.calls_at` drives the destination filter.** Adapters list the
   stop codes a service calls at; the core keeps rows that match the configured
   destinations. Adapters do no filtering of their own.
7. **Adapters produce full timezone-aware datetimes.** The core never parses
   "23:58"-style times, so midnight needs no special handling in the core.
8. **The core catches every source exception,** not only `SourceError`. It keeps
   the last good data and reports the message in `SourceStatus.error`. An
   adapter bug shows as a stale warning instead of a dead board.
9. **Choosing adapters is config.** `main.py` holds two name-to-adapter tables;
   a new adapter is one file plus one line there.
10. **Walk times are routed once, then cached.** With `home` and a feed
    `location` in config, startup asks routing.openstreetmap.de (OSRM, foot
    profile, no key) and stores the answer in `walk_cache.json`. The server is
    asked again only when a coordinate changes. `walk_minutes` is the fallback.
    This is start-up wiring in `main.py`, not a port: the core still just
    receives a walk time.
11. **One config file, no environment variables.** API keys sit in
    `config.toml` with everything else. On the Pi, make it readable only by
    the service user.
12. **Bus times come from the BODS timetable, cached per stop.** The
    `bus_bods` source downloads the region's GTFS zip (about 200 MB) in a
    background thread once a day, keeps one stop's calls for the coming week
    in `timetable_<stop>.json`, and answers polls from that. The board never
    waits on the download, and a failed download leaves up to a week of
    timetable to run on.

    BODS has no stop predictions, so live times are derived from its vehicle
    positions (SIRI-VM). A live bus is matched to a timetabled trip by
    operator and the time it left its first stop (the feed's own journey
    numbers don't match the timetable's), placed on the trip's last 45
    minutes of route, and assumed to stay as late as it is now. Positions
    more than 300 m off the route or more than 5 minutes old are ignored,
    and an ambiguous match is left as a timetable time. To go easy on the
    API, live data is fetched only while a bus's leave-by time is within
    `live_window_minutes` (or a bus is already being followed), at most once
    a minute, backing off up to 15 minutes after errors.
13. **The first real display is e-ink, not a browser.** The target is a Pi
    Zero, which has too little memory for Chromium. `display = "eink"` drives
    a Waveshare 2.13" e-Paper HAT V4 (250x122, black and white). It redraws
    only when the picture changes, with a full ghost-clearing refresh every
    60 updates. `display = "eink_preview"` writes the same picture to
    `eink_preview.png` for developing on a PC. This display and the setup
    wizard are the only parts that need third-party packages (`requirements.txt`).

## Setting up the Pi

See [docs/setup-guide.md](docs/setup-guide.md).

## Privacy

`config.toml`, `walk_cache.json` and `timetable_*.json` hold your home, stop
and API keys and are git-ignored. Setting `home` sends those coordinates to
routing.openstreetmap.de; leave it out to keep everything local.

The setup wizard sends the address or postcode you type to OpenStreetMap
(nominatim.openstreetmap.org) to find where it is, and your home and stop
coordinates to routing.openstreetmap.de to guess the walk time.

## Not built yet

The rail adapter (on hold), the web kiosk display (on hold), disruption messages,
per-source poll intervals, night dimming. Search the code for
`ponytail:` to find each deliberate shortcut and when to revisit it.
