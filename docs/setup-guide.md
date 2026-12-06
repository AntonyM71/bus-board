# Setup guide

This guide assumes you can use a command line and flash an SD card, and nothing
else. Allow about an hour, most of it waiting.

## 1. What it does and where it works

A small e-ink panel on a Raspberry Pi lists your next buses and the time to
leave home for each. When it is time, it says "GO NOW". The times come from the
Bus Open Data Service (BODS), so the board works for **buses in England only**.

![The panel, showing demo data](board.png)

## 2. What you need

- A Raspberry Pi Zero 2 W with a GPIO header: buy the "WH" version, or solder one on.
- A Waveshare 2.13" e-Paper HAT V4 (250x122, black and white).
- A microSD card of 8 GB or more.
- A 5 V micro-USB power supply.
- A computer that can write SD cards (built-in slot or reader) and reach the Pi over the network.

## 3. Get a BODS API key (optional, for live times)

Without a key, the board shows timetable times marked with `*`. With a free key,
it also shows how late each bus is running.

1. Register at <https://data.bus-data.dft.gov.uk/> (the BODS site).
2. Sign in, and copy the API key from your account page.
3. Keep it for step 7, or add it later (step 8).

Approval can take a while; you can skip this step and come back.

## 4. Flash the card

1. Install Raspberry Pi Imager on your computer and start it.
2. Choose device **Raspberry Pi Zero 2 W**, operating system **Raspberry Pi OS Lite (64-bit)**, and your SD card for storage.
3. Choose to customise the settings, and set:
   - a hostname, such as `busboard` (this guide writes it as `<hostname>`);
   - a username and password (written here as `<username>`);
   - your Wi-Fi name and password. The Zero 2 W sees only **2.4 GHz** Wi-Fi;
   - the time zone `Europe/London`;
   - **SSH** with password login, on the Services tab.
4. Write the card.

## 5. First boot and SSH

1. With the Pi unplugged, press the e-ink HAT onto the 40-pin header.
2. Insert the card and power on.
3. Wait. The Pi can take 10 minutes to answer after its first boot.
4. On your computer, open a terminal and run:

       ssh <username>@<hostname>.local

   Type `yes` at the fingerprint question, then your password.

If it fails:

- **Connection refused**: the Pi is still booting. Wait a few minutes and try
  again. If it keeps refusing, SSH is off. Unplug the Pi and put the card back
  in your computer, which shows a drive called `bootfs`. Create an empty file
  named `ssh`, with no extension, at the top level of that drive:

  | Computer | Command |
  |----------|---------|
  | Windows (PowerShell) | `New-Item E:\ssh` (use the drive letter `bootfs` has) |
  | macOS | `touch /Volumes/bootfs/ssh` |
  | Linux | `touch /media/$USER/bootfs/ssh` |

  Eject the card, put it back in the Pi, power on, and wait a couple of minutes
  before you try again. The Pi deletes the file once it has turned SSH on.
- **Could not resolve hostname**: either the Pi is not on your network yet
  (check the Wi-Fi details, and that the network is 2.4 GHz), or your computer
  cannot find `.local` names. Look up the Pi's address in your router's device
  list and run `ssh <username>@<address>`.

## 6. Get the code

While SSHed into the Pi:

    sudo apt install -y git
    git clone https://github.com/AntonyM71/bus-board.git
    cd bus-board

## 7. Install, configure and start

    sh deploy/setup.sh

The script installs the packages, turns on SPI for the panel, and sets up a
Python environment. Finding no `config.toml`, it then starts the setup wizard.
Move with the arrow keys, tick with Space, and accept with Enter. Enter alone
accepts the answer in square brackets. Ctrl+C stops the wizard and writes
nothing.

The wizard asks for:

1. **Your address or postcode.** The wizard sends only this to OpenStreetMap,
   to find where you live. Confirm the place it shows.
2. **Your bus timetable region.** It guesses from your address; confirm or choose.

   It then downloads that region's timetable: about 200 MB, which takes a
   minute on a good connection. Next it searches the timetable for stops near
   you. On a Zero this takes a few minutes, with only a message on screen.
3. **The stop you leave from.** It lists the stops nearest your home, with the
   services that call at each and where they go. Once you pick one, it reads
   that stop's timetable. On a Zero this takes **around 10 minutes**; this is
   normal.
4. **Where you want to go.** Tick the places. The board shows buses to any of them.
5. **Names for services** with terse codes. Press Enter to keep the code.
6. **Minutes to walk to the stop.** Accept the wizard's guess or type your own.
7. **Minutes to spare at the stop.**
8. **Your BODS API key** from step 3. Press Enter to skip.
9. **The display.** Choose the Waveshare e-ink HAT.

The wizard writes `config.toml` and the stop's timetable file. Setup then
installs the board as a service that starts at power-on and restarts after a
crash. The wizard has already read the timetable, so the panel shows the board
as soon as setup finishes.

## 8. Change settings later

Run the wizard again, then restart the board:

    cd ~/bus-board
    .venv/bin/python -m transport_board.wizard
    sudo systemctl restart bus-board

The wizard asks before replacing your `config.toml`. You can also edit
`config.toml` by hand (`nano config.toml`) and restart. `config.example.toml`
lists every setting.

## 9. Check it works

    journalctl -u bus-board -f

Press Ctrl+C to leave. You may see:

- `bus live data ok`: live times are working.
- `bus live data unavailable: ...`, followed by the reason. The board carries
  on with timetable times. Without an API key, expect this.
- `bus: ...`: the bus source has a problem, such as no network. The board keeps
  showing the last good times, and warns when they grow old.

The clock in the panel's corner shows the time of the last update. While it
moves, the board is running.

## 10. Update

    cd ~/bus-board
    git pull
    sudo systemctl restart bus-board

If the update changes the installed packages, run `sh deploy/setup.sh` again.
It keeps your `config.toml`.

## 11. Troubleshooting

- **The panel says "No buses".** Perhaps none run to your places soon, late at
  night for example. If some should, check the log (step 9).
- **The picture is upside down.** Add `eink_rotate = true` to `config.toml`,
  then restart the board.
- **Faint ghost images.** Add `eink_full_refresh_every = 30` to `config.toml`
  (the default is 60) for more frequent clearing refreshes, then restart.
- **Wrong stop, destination or walk time.** Run the wizard again (step 8).
- **The wizard stopped with "no config.toml was written".** Run `sh deploy/setup.sh` again.
