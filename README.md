# Transport departure board

A small e-ink panel that lists the next buses and when to leave home for each.

To build one, follow the [setup guide](docs/setup-guide.md).

## Run

The board needs Python 3.11+. With the console display it needs nothing else;
the e-ink display and the setup wizard need the packages in `requirements.txt`.

    python -m transport_board.main demo.toml          # demo board from fake data, refreshing
    python -m transport_board.main demo.toml --once   # print one board and exit
    python -m unittest discover tests                 # tests, including the import-rule check

The setup wizard writes `config.toml` for your own stop. `config.example.toml`
shows every setting.

## Layout

    transport_board/
      core/        domain.py, ports.py, board_service.py   (pure logic)
      adapters/    sources/, displays/, system/            (one file per adapter)
      main.py      composition root: the only place adapters are named
    tests/

The [decision records](docs/adr/README.md) explain why it is built this way.

## Privacy

`config.toml`, `walk_cache.json` and `timetable_*.json` hold your home, your
stop and your API keys. Git ignores all three.

If you set `home`, the board sends your home and stop coordinates to
routing.openstreetmap.de to time the walk; leave it out to keep everything local. The setup wizard sends the
address or postcode you type to nominatim.openstreetmap.org to find it, and
your home and stop coordinates to routing.openstreetmap.de to guess the walk.

## Not built yet

Rail times and the web kiosk display (both on hold), disruption messages,
per-source poll intervals and night dimming. Each deliberate shortcut in the
code carries a `ponytail:` comment saying when to revisit it.
