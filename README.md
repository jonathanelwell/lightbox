# lightbox

8-channel Christmas light controller running on a Raspberry Pi 3 (Raspbian 11, Python 3.9).
Lights are switched through relays on GPIO pins. A web UI on the Pi manages a song library,
an 8-channel sequence editor per song, and plays shows (music plus lights). MQTT ON/OFF
(e.g. from Home Assistant) still works.

**Web UI:** http://10.85.125.40:8080/

## Features

- **Show queue / song library:** drag-and-drop upload (MP3/WAV/OGG/FLAC/M4A, up to 60 MB), rename, delete.
  Drag ⠿ or use ↑↓ to set the play order. Untick "In queue" to skip a song, and use "Set as next" to choose what plays next.
- **Show button** (physical pin 37 / BCM 26):
  - A press while idle plays the "Up next" song, and the queue moves on to the following one. It loops back to the top after the last song.
  - While a show plays, presses are ignored for the **lockout** (Settings, default 10 s). After that, a press stops the show, and the next press plays the next song.
  - **Quiet hours** (Settings, off by default): between the set times the button can't start a show, but it can
    still stop one. Windows like 22:00–07:00 run past midnight. Uses the Pi's local clock and timezone.
  - **Press filtering** (Settings): the pin must stay at a new level for the **debounce** time (default 30 ms), and a
    press only counts once it's been held for the **minimum press** time (default 100 ms). The show reacts as soon as
    the minimum is reached, while the button is still held.
  - **Button press log** (History → Button presses): every press that gets past the debounce, with the date/time (to
    the millisecond), how long it was held, and what it did (started/stopped a show, ignored for lockout/quiet
    hours/empty queue, or too short). Shorter blips are counted as "glitches" rather than logged one by one. The page
    shows the pin live, and the log downloads as CSV. Stored in `data/button_presses.jsonl` (newest 5,000 kept). If
    it shows false presses, try a stronger pull-up (e.g. 4.7 kΩ), about 100 nF from the pin to GND, or shorter or
    twisted wire.
  - "Simulate button press" on the Queue page does the same thing (and is logged as simulated).
  - Manual "Play on lights" doesn't move the queue, and Stop in the web UI always works.
- **Sequence editor:** waveform, time ruler and 8 channel lanes.
  - Drag in a lane to add an ON block. Drag blocks to move them and their edges to resize. Shift-click to multi-select. Right-click or Del to delete.
  - Ctrl+Z and Ctrl+Shift+Z undo and redo.
  - **Copy/paste sections:** drag across the waveform to highlight a time span on all channels, or Shift+drag in the
    lanes to highlight some channels. Ctrl+C / Ctrl+X copy or cut it, and Ctrl+V pastes at the playhead (click the ruler
    to place it). A pasted section replaces what was there. Ctrl+D duplicates it straight after, and Del clears it.
    Selected blocks can be copied too, and they merge in when pasted. The clipboard works across songs.
  - **Beat grid:** BPM (or tap tempo), beat-1 offset and a 1/4–1/32 grid with snapping. Hold Alt to bypass snapping.
  - **Live recording:** turn on Record, play the song, and hold keys 1–8 to switch channels on.
  - Preview bulbs show which channels are on at the playhead. Autosaves.
  - **Trim:** drag the yellow handles at either end of the waveform, or use the trim bar (start/end in seconds, "here"
    buttons for the playhead, **Auto-trim silence**, Reset). Optional fade in/out. The audio file isn't changed: mpv
    plays only the trimmed part (`--start`/`--end`, fades via `afade`), and sequence blocks keep their place. Blocks in
    the cut-off audio are flagged and don't play. The editor preview stops at the trim end, and the library, status and
    play history all use the trimmed length.
- **Play on lights:** the Pi plays the song through `mpv` and switches the relays in time with it.
- **Play history** (History page): every show is logged when it ends, with the date and time, the song, how it was
  started (button, simulated button or web UI), how much played out of the song's length, and whether it played to
  the end or what stopped it. Download it as CSV or clear it. Stored in `data/plays.jsonl` and trimmed to the newest
  5,000 entries once it passes 2 MB.
- **Master volume:** the slider in the header (and 🔊 to mute) sets the Pi's ALSA headphone mixer. It uses the
  mapped scale, so the slider sounds even across its range. The level is saved and restored when the service starts.
- **Settings:**
  - channel names
  - per-channel **turn-on lead** (ms): switches that relay on early to make up for lights that are slow to come on. It applies to ON edges only, at playback time, and the sequences aren't changed.
  - audio latency compensation
  - **lights after a show** (finished, or stopped with the button or UI Stop): back to how they were before the
    show, all on, or all off (the default). MQTT ON/OFF and All on / All off set the lights directly instead.
  - manual relay test switches

## Layout

| Path | What it is |
| --- | --- |
| `lightbox.py` | Entry point, run by `lightbox.service`. Starts relays, MQTT, show player and web server in one process. |
| `app/hardware.py` | Relay channels (falls back to fake relays when not on a Pi). |
| `app/player.py` | Show player: mpv playback plus relay scheduling synced to mpv's position. Button press logic. |
| `app/button.py` | Show button input: debounce, minimum press time and the button press log. |
| `app/volume.py` | Master volume through `amixer` (simulated when there's no ALSA). |
| `app/store.py` | JSON file storage for songs, sequences, settings and the show queue. |
| `app/web.py` | Flask REST API (`/api/...`) and static UI. |
| `app/mqtt_bridge.py` | MQTT ON/OFF. ON/OFF stops any running show. |
| `web/` | Svelte 5 + Vite frontend; `npm run build` → `web/dist`. |
| `lightbox_config.example.py` | Template for settings. The real `lightbox_config.py` lives only on the Pi (git-ignored). |
| `tools/` | Hand-run test scripts: `allon.py`, `alloff.py`, `sequence.py`. |
| `systemd/lightbox.service` | systemd unit (installed at `/lib/systemd/system/lightbox.service`). |
| `deploy.ps1` | Builds the UI, copies code to the Pi and restarts the service. |

The Pi stores data in `/srv/lightbox/data/` (`settings.json`, `queue.json`, `plays.jsonl` and `songs/<id>/{song.json, audio.*, peaks.json, sequence.json}`).
Deploys never touch it. Sequence intervals are `[start_ms, end_ms]` per channel.

### Channel → GPIO (BCM) map

| Ch | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Pin | D17 | D27 | D22 | D23 | D24 | D25 | D5 | D6 |

Relays are active-low: `False` = on, `True` = off.

| Input | Pin |
| --- | --- |
| Show button | BCM 26 (`D26`) = physical pin 37 ("GPIO 25" on WiringPi pinouts). External pull-up; pressed = low. Debounce and minimum press time are set on the Settings page. Change it with `button_pin` in `lightbox_config.py`. |

The speaker is on the Pi's 3.5 mm headphone jack (the default ALSA output).

## Development

Requires [Node.js](https://nodejs.org/) (LTS) on the Windows PC to build the UI.

```powershell
.\deploy.ps1                  # build UI, copy code, restart service
.\deploy.ps1 -InstallDeps     # first time: apt install mpv, pip install flask + waitress on the Pi
.\deploy.ps1 -InstallService  # also reinstall the systemd unit
.\deploy.ps1 -SkipBuild       # reuse the existing web/dist
```

Or use **Terminal → Run Build Task** (Ctrl+Shift+B) → *Deploy to Pi*.

### Running locally

The backend runs on Windows with fake relays, no MQTT, and lights-only shows (no mpv):

```powershell
python -m venv .venv; .venv\Scripts\pip install flask waitress
.venv\Scripts\python lightbox.py          # http://localhost:8080, data in .\data
cd web; npm install; npm run dev          # http://localhost:5173 with hot reload, proxies /api to :8080
```

To develop the UI against the real Pi instead, run `$env:LIGHTBOX_API='http://10.85.125.40:8080'; npm run dev`.

### Running the tools

The tools grab the same GPIO pins as the service, so stop it first:

```bash
sudo systemctl stop lightbox
python3 /srv/lightbox/tools/sequence.py
sudo systemctl start lightbox
```

## Pi setup notes

- Python deps: `paho-mqtt`, `adafruit-blinka` (`board`, `digitalio`), `flask`, `waitress`. System: `mpv`.
- Code lives in `/srv/lightbox` (owner `pi`), service runs as root. Web UI on port 8080 (Apache already uses port 80).
- Optional settings in `lightbox_config.py`: `web_port`, `data_dir`, `audio_device`, and `mixer_card` / `mixer_control`
  for the volume slider (default `Headphones` / `Headphone`). Run `mpv --audio-device=help` to list output devices, and `amixer -c Headphones scontrols` to list mixer controls.
- Test audio output with `speaker-test -c2 -t wav` or `aplay -l`. If lights and music drift apart by a constant amount, adjust **Audio latency** in Settings.
