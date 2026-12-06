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

See [docs/adr/](docs/adr/README.md): one record per decision.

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
