# lightbox — notes for Claude

8-channel Christmas light controller on a Raspberry Pi 3. It has a web UI for a song library, per-song sequence editor and show playback. Development happens on Windows, and code is deployed to the Pi over SSH.

## The Pi
- Host `pi@10.85.125.40` (hostname `lightbox`), SSH key auth from this PC, passwordless `sudo`.
- Raspbian 11 bullseye, **32-bit (armv7l)**, 1 GB RAM, Python 3.9. Claude Code cannot run on the Pi. Run everything from Windows and use `ssh` for remote commands. Keep Python code 3.9-compatible (no `match`, no `X | Y` type unions).
- Code lives in `/srv/lightbox`, run as root by `lightbox.service` (`/usr/bin/python /srv/lightbox/lightbox.py`). Web UI on port 8080 (Apache already uses port 80).
- Data (songs, sequences, settings) lives in `/srv/lightbox/data` and is never touched by deploy.
- Deps on the Pi: `paho-mqtt` (1.x API), `adafruit-blinka` (`board`, `digitalio`), `flask`, `waitress`, and `mpv` (apt). `.\deploy.ps1 -InstallDeps` installs the latter three.

## Architecture
- One process owns the GPIO: `lightbox.py` starts `app/hardware.Relays`, the MQTT bridge, `app/player.ShowPlayer` and the Flask app (`app/web.py`, served by waitress).
- `ShowPlayer.play(song_id)` is the entry point for starting a show. The future GPIO button should call it.
- The show player syncs relays to mpv's `time-pos` over the JSON IPC socket. Without mpv (Windows) it runs on the monotonic clock with lights only.
- Waveform peaks are computed in the browser at upload time (`web/src/lib/peaks.js`), so the Pi never decodes audio.
- Frontend: Svelte 5 + Vite in `web/`, built to `web/dist` (git-ignored). The editor timeline is a canvas (`web/src/lib/timeline.js` draws it, and `web/src/routes/Editor.svelte` handles interaction).

## Rules
- **Never commit secrets.** The repo is public. MQTT settings live only in `/srv/lightbox/lightbox_config.py` on the Pi (git-ignored). `lightbox_config.example.py` is the template. Don't print the real file's contents.
- Files that run on the Pi must be LF (`.gitattributes` enforces this).
- Deploy with `.\deploy.ps1` (needs Node.js on Windows to build the UI). Flags: `-InstallService`, `-InstallDeps`, `-SkipBuild`, `-NoRestart`. It never touches `lightbox_config.py` or `data/`.
- `tools/*.py` use the same GPIO pins as the service. Stop `lightbox` before running them on the Pi.
- Git branch is `master`.

## Hardware
- Relays on BCM pins D17, D27, D22, D23, D24, D25, D5, D6 (channels 1–8), **active-low** (`False` = on).

## Planned work
- GPIO button to start a show (pin and wiring still needed from the user). It should call `ShowPlayer.play()`.
- Photo-overlay preview: a photo of the house with lights off, plus one photo per channel on, blended in the browser to preview a show. The editor's preview bulb strip is where this goes.
- Speaker: the output device isn't decided yet. Set `audio_device` in `lightbox_config.py` once it is.
- Decided: MQTT ON/OFF stops a running show.
