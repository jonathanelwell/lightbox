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
- `ShowPlayer.play(song_id, source)` starts a show. `ShowPlayer.button_press()` is the show button logic:
  - Idle: play the queue's next song. `source="queue"` advances the pointer when the show starts.
  - Playing within the lockout: ignore the press.
  - Playing after the lockout: stop the show.
  - Idle during quiet hours (`settings.quiet_hours` {enabled, start, end} "HH:MM", Pi local time, can wrap midnight; `player.in_quiet_hours`): ignore the press (`"quiet"`). Stopping still works, and so does manual play.
- `app/button.py` polls the button pin (default `D26` = physical pin 37, active-low) every 5 ms. `PressDetector` is pure logic, fed `(value, monotonic time)`. It applies `settings.button_debounce_ms` to both edges and fires once a press has been held `settings.button_min_press_ms`, while it's still held. `player.button_press` runs in its own thread so the pin keeps being timed. The settings are re-read once a second while idle. Every debounced press goes to `data/button_presses.jsonl` (`Store.log_press` / `get_presses` / `clear_presses`) with `at` (local ISO with ms), `duration_ms`, `counted`, `result` (the `button_press` result, or `too_short`), `glitches_before` (sub-debounce low blips, counted but not logged one by one) and `source` (`button` / `simulated`), plus `stuck` for presses held more than 30 s. `POST /api/button` simulates a press and logs it. The UI is `web/src/routes/ButtonLog.svelte` (`#/history/button`, `/api/button/presses`); status includes `button: {down, glitches, presses_logged}`. Both logs share `Store._append_jsonl` / `_read_jsonl`.
- The queue (order, enabled flags, next pointer) is in `data/queue.json` (`Store.get_queue` / `set_queue` / `next_in_queue` / `advance_queue`).
- Per-channel turn-on lead (`settings.channel_offsets_ms`, positive = earlier) is applied in `player.compile_sequence`. Only ON edges move, overlapping blocks merge, and stored sequences and the editor preview are unaffected.
- The show player syncs relays to mpv's `time-pos` over the JSON IPC socket. Without mpv (Windows) it runs on the monotonic clock with lights only.
- After a show ends (finished, button stop or UI stop), `ShowPlayer._apply_end_state` sets the lights from `settings.after_show`: `restore` (the state captured when the first of back-to-back shows started), `on` or `off`. `stop(end_state=False)` skips this for MQTT ON/OFF, all on/off, and a show replacing another.
- Play log: when a show thread ends, `ShowPlayer._log_play` appends one JSON line to `data/plays.jsonl` (`Store.log_play` / `get_plays` / `clear_plays`) with `started_at`/`ended_at` (local ISO), song, `trigger` (`button` / `simulated_button` / `web`), `played` vs `song_duration`, `result` (`finished` / `stopped` / `error`) and `stopped_by` (the `by=` passed to `ShowPlayer.stop`: `web`, `button`, `simulated_button`, `mqtt`, `relay_test`, `song_deleted`, `replaced`). The UI is `web/src/routes/History.svelte` (`/api/plays`, `/api/plays.csv`).
- Master volume (`app/volume.py`) runs `amixer -M -c Headphones sset Headphone N%`. It's saved as `settings.volume` (`PUT /api/volume`) and re-applied at startup. The header slider is `web/src/lib/VolumeControl.svelte`.
- Trim is non-destructive. `song.json` has `trim_start`, `trim_end` (`null` means the end of the file), `fade_in` and `fade_out`, set with `PATCH /api/songs/<id>` and validated in `Store._apply_trim`. `store.play_window(meta)` gives (start, end) in audio-file time, and `length` is derived (never stored) and added by `get_song`/`list_songs`. Sequences stay in audio-file time. The player passes `player.mpv_trim_args` (`--start`, `--end`, lavfi `afade` using file timestamps, verified on mpv 0.32), and status `position`/`duration` and the play log count from the trim start.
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
- Show button on BCM 26 (physical pin 37). The user's pinout calls it "GPIO 25" (WiringPi numbering). BCM 25 is the channel 6 relay, so don't confuse them.
- Speaker on the 3.5 mm headphone jack (default ALSA output).

## Planned work
- Photo-overlay preview: a photo of the house with lights off, plus one photo per channel on, blended in the browser to preview a show. The editor's preview bulb strip is where this goes.
- Decided: MQTT ON/OFF stops a running show. Manual "Play on lights" doesn't move the queue. The lockout applies only to the physical button.
