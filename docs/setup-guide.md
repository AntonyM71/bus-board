# Setup guide

You need to be comfortable with a command line and with flashing an SD card.
No other experience with this project is assumed. Allow an hour or so, most of
it waiting.

## 1. What it does and where it works

A small e-ink panel on a Raspberry Pi that shows your next buses, with the time
you need to leave home to catch each one. It says "GO NOW" when it is time. The
times come from the Bus Open Data Service (BODS), so this works for **buses in
England only**.

![The panel, showing demo data](board.png)

## 2. What you need

- Raspberry Pi Zero 2 W with a soldered GPIO header (the "WH" version, or solder one on).
- Waveshare 2.13" e-Paper HAT V4 (250x122, black and white).
- A microSD card, 8 GB or more.
- A 5 V micro-USB power supply.
- A computer with an SD card slot (or a reader), to flash the card and to connect to the Pi.

## 3. Get a BODS API key (optional, for live times)

Without a key the board shows timetable times, marked with `*`. With a free
key it also shows how late a bus is running.

1. Register at <https://data.bus-data.dft.gov.uk/> (the BODS site).
2. After signing in, find your API key on your account page and copy it.
3. Keep it for step 7. You can also add it later (step 8).

Approval is not always instant, so you can skip this now and come back.

## 4. Flash the card

1. Install Raspberry Pi Imager on your computer and start it.
2. Device: **Raspberry Pi Zero 2 W**. Operating system: **Raspberry Pi OS Lite (64-bit)**. Storage: your SD card.
3. Choose to customise the settings, and set:
   - hostname, for example `busboard` (the rest of this guide writes it as `<hostname>`);
   - a username and password (written here as `<username>`);
   - your Wi-Fi name and password. The Zero 2 W only sees **2.4 GHz** Wi-Fi;
   - time zone `Europe/London`;
   - on the Services tab, turn on **SSH** (password login).
4. Write the card.

## 5. First boot and SSH

1. With the Pi unplugged, press the e-ink HAT onto the 40-pin header.
2. Put the card in, and power on.
3. Wait. The first boot can take up to 10 minutes before the Pi answers.
4. From your computer, in a terminal:

       ssh <username>@<hostname>.local

   Type `yes` to the fingerprint question, then your password.

If it fails:

- **Connection refused**: the Pi is still booting. Wait a few minutes and try again.
  If it keeps refusing, SSH was not switched on. Put the card back in your computer and
  create an empty file called `ssh` on its boot drive, then try again.
- **Could not resolve hostname**: the Pi is not on your network yet (check the Wi-Fi
  details and that it is 2.4 GHz), or your computer does not support `.local` names.
  Find the Pi's address in your router's device list and use `ssh <username>@<address>`.

## 6. Get the code

On the Pi:

    sudo apt install -y git
    git clone https://github.com/AntonyM71/bus-board.git
    cd bus-board

## 7. Install, configure and start

    sh deploy/setup.sh

This installs the packages, turns on SPI (which the panel needs), and sets up a
Python environment. Then, because there is no `config.toml` yet, it starts the
setup wizard. Use the arrow keys, Space to tick, and Enter to accept. The
answer in square brackets is what you get if you just press Enter. Ctrl+C
stops without writing anything.

The wizard asks:

1. **Your address or postcode.** This is sent to OpenStreetMap to find your
   position. Nothing else about you is sent. Confirm the place it shows.
2. **Bus timetable region.** It guesses from your address; confirm or choose.
3. It then downloads that region's timetable (about 200 MB; about a minute on
   a good connection). Then it searches it for the stops near you, which takes
   a few minutes on a Zero with nothing on screen but a message.
4. **Which stop you leave from.** The stops nearest your home, with the
   services that call at each and where they go. Once you pick, it reads the
   timetable for that stop, which takes **around 10 minutes** on a Zero; this
   is normal.
5. **Where you want to go.** Tick the places. The board shows buses that go
   to any of them.
6. **Names for services** with terse codes (press Enter to keep the code).
7. **Minutes to walk to the stop.** It works out a guess; accept it or type your own.
8. **Minutes to spare at the stop.**
9. **Your BODS API key** from step 3, or Enter to skip.
10. **Which display.** Choose the Waveshare e-ink HAT.

It then writes `config.toml` and the stop's timetable file, and setup carries
on: it installs the board as a service that starts at power-on and restarts if
it crashes. When it finishes, the panel shows the board straight away: the
wizard has already read the timetable.

## 8. Changing settings later

Run the wizard again, then restart the board:

    cd ~/bus-board
    .venv/bin/python -m transport_board.wizard
    sudo systemctl restart bus-board

It will ask before replacing your existing `config.toml`. You can also edit
`config.toml` by hand (`nano config.toml`) and restart. `config.example.toml`
lists every setting.

## 9. Checking it works

    journalctl -u bus-board -f

(Ctrl+C to leave.) You may see:

- `bus live data ok`: live times are working.
- `bus live data unavailable: ...`: the reason follows. The board carries on with
  timetable times. With no API key this is expected.
- `bus: ...`: the bus source has a problem (for example no network). The board keeps
  showing the last good times and warns when they get old.

The clock in the corner of the panel is the time of the last update. If it keeps
moving, the board is running.

## 10. Updating

    cd ~/bus-board
    git pull
    sudo systemctl restart bus-board

Run `sh deploy/setup.sh` again if the update changes the installed packages. It
keeps your `config.toml`.

## 11. Troubleshooting

- **The panel says "No buses".** There may truly be no bus to your places in the
  next while (late at night, say). If there should be, check the log (step 9).
- **Upside down.** Add `eink_rotate = true` to `config.toml`, then restart the board.
- **Faint ghost images.** Add `eink_full_refresh_every = 30` (default 60) to
  `config.toml` for a full clearing refresh more often, then restart.
- **Wrong stop, destination or walk time.** Run the wizard again (step 8).
- **Wizard stopped with "no config.toml was written".** Run `sh deploy/setup.sh` again.
