"""Relay outputs. Channels are numbered 1-8; relays are active-low."""

import logging
import threading

log = logging.getLogger(__name__)

CHANNEL_COUNT = 8

# Relays are active-low: driving the pin low (False) switches the relay on.
CHANNEL_ON = False
CHANNEL_OFF = True

# Channel number -> BCM pin name on the `board` module.
PIN_NAMES = {1: "D17", 2: "D27", 3: "D22", 4: "D23", 5: "D24", 6: "D25", 7: "D5", 8: "D6"}


class _FakePin:
    """Stand-in for digitalio.DigitalInOut when not running on the Pi."""

    def __init__(self, name):
        self.name = name
        self.value = CHANNEL_OFF


def _open_pins():
    try:
        import board
        from digitalio import DigitalInOut, Direction
    except (ImportError, NotImplementedError, RuntimeError) as exc:
        log.warning("GPIO not available (%s); using fake relays", exc)
        return {ch: _FakePin(name) for ch, name in PIN_NAMES.items()}, True

    pins = {}
    for ch, name in PIN_NAMES.items():
        pin = DigitalInOut(getattr(board, name))
        pin.direction = Direction.OUTPUT
        pin.value = CHANNEL_OFF
        pins[ch] = pin
    return pins, False


class Relays:
    """Thread-safe access to the 8 relay channels. `on` is a plain bool."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pins, self.fake = _open_pins()
        self._state = {ch: False for ch in self._pins}

    def set(self, channel, on):
        on = bool(on)
        with self._lock:
            if self._state[channel] == on:
                return
            self._pins[channel].value = CHANNEL_ON if on else CHANNEL_OFF
            self._state[channel] = on
        if self.fake:
            log.info("relay %d %s", channel, "ON" if on else "off")

    def set_many(self, states):
        """states: dict channel -> bool. Only changed channels are written."""
        for ch, on in states.items():
            self.set(ch, on)

    def set_all(self, on):
        self.set_many({ch: on for ch in self._pins})

    def state(self):
        with self._lock:
            return dict(self._state)
