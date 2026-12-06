# Transport departure board

A small e-ink panel by the front door that tells you when to leave for the bus.

![The board, showing demo data](docs/board.png)

Timetable apps tell you when the bus comes. This board tells you when to walk
out of the door. It knows how long the walk to your stop takes, adds a minute or
two to spare, and counts down to that moment. When it arrives, the panel says
**GO NOW**.

- **Live, where your bus is.** With a free API key, the board follows the buses
  on the road and shows how late each is running (`+3`), so you leave for the
  bus that is actually coming. Without one, it falls back to the timetable.
- **Only your buses.** Pick the places you travel to; the board hides every
  service that doesn't go there.
- **Glanceable and silent.** E-ink reads at a glance, needs no backlight, and holds its picture without power. No screen glow, no phone to
  unlock.
- **Cheap and small.** A Raspberry Pi Zero 2 W and a 2.13" Waveshare panel are
  the only hardware.
- **Set up in about an hour.** A wizard takes your postcode, finds the stops
  near you, and writes the config. You never look up a stop code.
- **Private by design.** Your address, stop and keys stay in a local config
  file. The board talks only to the Bus Open Data Service and, optionally,
  OpenStreetMap's walking router.

Reading the board above: leave now for the 18:30 X1. Next comes an X1 now due at
18:43, 3 minutes late; leave for it in 13 minutes. A `*` marks a timetable
time with no live data.

It covers buses anywhere in England, using the government's open bus data.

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
