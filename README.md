# lightbox

8-channel Christmas light controller running on a Raspberry Pi 3 (Raspbian 11, Python 3.9).
Lights are switched through relays on GPIO pins and controlled over MQTT (e.g. from Home Assistant).

## Layout

| Path | What it is |
| --- | --- |
| `lightbox.py` | Main controller, run by `lightbox.service`. Listens on MQTT for `ON` / `OFF`. |
| `lightbox_config.example.py` | Template for MQTT settings. The real `lightbox_config.py` lives only on the Pi (git-ignored). |
| `tools/` | Hand-run test scripts: `allon.py`, `alloff.py`, `sequence.py`. |
| `systemd/lightbox.service` | systemd unit (installed at `/lib/systemd/system/lightbox.service`). |
| `deploy.ps1` | Copies code to the Pi and restarts the service. |

### Channel → GPIO (BCM) map

| Ch | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Pin | D17 | D27 | D22 | D23 | D24 | D25 | D5 | D6 |

Relays are active-low: `False` = on, `True` = off.

## Development

Edit locally in VS Code, then deploy:

```powershell
.\deploy.ps1                  # copy code + restart service
.\deploy.ps1 -InstallService  # also reinstall the systemd unit
```

Or use **Terminal → Run Build Task** (Ctrl+Shift+B) → *Deploy to Pi*. Other tasks: follow logs, service status.

Deploy uses SSH key auth to `pi@10.85.125.40` and never overwrites `/srv/lightbox/lightbox_config.py`.

### Running the tools

The tools grab the same GPIO pins as the service, so stop it first:

```bash
sudo systemctl stop lightbox
python3 /srv/lightbox/tools/sequence.py
sudo systemctl start lightbox
```

## Pi setup notes

- Python deps: `paho-mqtt`, `adafruit-blinka` (`board`, `digitalio`).
- Code lives in `/srv/lightbox` (owner `pi`), service runs as root.
