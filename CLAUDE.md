# lightbox — notes for Claude

8-channel Christmas light controller on a Raspberry Pi 3. Development happens on Windows; code is deployed to the Pi over SSH.

## The Pi
- Host `pi@10.85.125.40` (hostname `lightbox`), SSH key auth from this PC, passwordless `sudo`.
- Raspbian 11 bullseye, **32-bit (armv7l)**, 1 GB RAM, Python 3.9. Claude Code cannot run on the Pi; run everything from Windows and use `ssh` for remote commands.
- Code lives in `/srv/lightbox`, run as root by `lightbox.service` (`/usr/bin/python /srv/lightbox/lightbox.py`).
- Deps on the Pi: `paho-mqtt` (1.x API), `adafruit-blinka` (`board`, `digitalio`).

## Rules
- **Never commit secrets.** The repo is public. MQTT settings live only in `/srv/lightbox/lightbox_config.py` on the Pi (git-ignored). `lightbox_config.example.py` is the template. Don't print the real file's contents.
- Files that run on the Pi must be LF (`.gitattributes` enforces this).
- Deploy with `.\deploy.ps1` (`-InstallService` to also install `systemd/lightbox.service`). It never touches `lightbox_config.py`.
- `tools/*.py` use the same GPIO pins as the service; stop `lightbox` before running them on the Pi.
- Git branch is `master`.

## Hardware
- Relays on BCM pins D17, D27, D22, D23, D24, D25, D5, D6 (channels 1–8), **active-low** (`False` = on).

## Planned work (not started)
Add a remote button that plays music through a speaker with the lights sequenced to it. Still need from the user:
1. Button GPIO pin and wiring (to GND or 3.3V), or wireless receiver type.
2. Speaker connection (3.5 mm jack, USB sound card, I2S amp, Bluetooth).
3. Song files available? Hand-timed sequences per song vs. automatic beat detection.
4. Should MQTT ON/OFF still work while a song plays?
