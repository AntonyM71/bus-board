#!/bin/sh
# One-time Pi setup. Run on the Pi from the project folder:  sh deploy/setup.sh
# Safe to run again after copying over new code.
set -e
cd "$(dirname "$0")/.."
DIR="$(pwd)"

# Pillow, gpiozero and spidev from apt: prebuilt for the Pi, nothing to compile on a Zero.
sudo apt-get update
sudo apt-get install -y python3-venv python3-pil python3-gpiozero python3-lgpio python3-spidev python3-rich python3-prompt-toolkit git
sudo raspi-config nonint do_spi 0  # 0 means enable

python3 -m venv --system-site-packages .venv
# --no-deps: the driver lists RPi.GPIO, which it does not use and which needs compiling.
.venv/bin/pip install --no-deps waveshare-epaper
.venv/bin/pip install questionary

# No config yet: ask the questions and write config.toml (and the timetable cache).
if [ ! -f config.toml ]; then
    .venv/bin/python -m transport_board.wizard || { echo "Setup stopped: no config.toml was written."; exit 1; }
fi

chmod 600 config.toml  # holds the API key

sudo tee /etc/systemd/system/bus-board.service >/dev/null <<EOF
[Unit]
Description=Bus departure board
# The Pi has no battery clock: after a power cut it boots with the time it last
# saved, so wait for the network clock or the leave-by times would be wrong.
Wants=network-online.target time-sync.target
After=network-online.target time-sync.target

[Service]
User=$(id -un)
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/python -m transport_board.main
Restart=on-failure
RestartSec=30

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable systemd-time-wait-sync  # makes time-sync.target wait for a real sync
sudo systemctl enable bus-board
sudo systemctl restart bus-board
echo "Started. Follow it with:  journalctl -u bus-board -f"
