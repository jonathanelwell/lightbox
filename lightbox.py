#! /usr/bin/python
"""Lightbox: 8-channel Christmas light controller.

Runs the relays, the MQTT ON/OFF bridge, the show player and the web UI in one
process (only one process can own the GPIO pins).
"""

import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app import mqtt_bridge  # noqa: E402
from app.button import start_button  # noqa: E402
from app.hardware import Relays  # noqa: E402
from app.player import ShowPlayer  # noqa: E402
from app.store import Store  # noqa: E402
from app.volume import Volume  # noqa: E402
from app.web import create_app  # noqa: E402

# Settings live in lightbox_config.py, which stays on the Pi and is not committed.
# See lightbox_config.example.py. Everything is optional so the app runs locally.
try:
    import lightbox_config as config
except ImportError:
    config = None

ON_PI = os.name == "posix"


def setting(name, default):
    return getattr(config, name, default) if config else default


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    data_dir = setting("data_dir", "/srv/lightbox/data" if ON_PI else os.path.join(HERE, "data"))
    port = int(setting("web_port", 8080))

    relays = Relays()
    store = Store(data_dir)
    player = ShowPlayer(relays, store, audio_device=setting("audio_device", None))
    mqtt_bridge.start(config, relays, player)
    # Show button: BCM 26 = physical pin 37 (labelled "GPIO 25" on WiringPi pinouts).
    button = start_button(setting("button_pin", "D26"), player.button_press, store)

    # Master volume on the headphone jack's ALSA mixer; restore the saved level.
    volume = Volume(setting("mixer_card", "Headphones"), setting("mixer_control", "Headphone"))
    saved = store.get_settings()["volume"]
    if saved is not None:
        try:
            volume.set(saved)
            logging.getLogger(__name__).info("volume restored to %d%%", saved)
        except Exception as exc:
            logging.getLogger(__name__).warning("couldn't restore volume: %s", exc)

    app = create_app(store, relays, player, volume, button)

    from waitress import serve
    logging.getLogger(__name__).info("web UI on port %d, data in %s", port, data_dir)
    serve(app, host="0.0.0.0", port=port, threads=6)


if __name__ == "__main__":
    main()
