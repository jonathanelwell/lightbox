"""Physical show button: active-low input (pulled up, pressed = low), debounced in software."""

import logging
import threading
import time

log = logging.getLogger(__name__)

POLL = 0.005     # seconds between pin reads
SETTLE = 0.03    # the pin must read the same for this long before a change counts


class Debouncer:
    """Feed raw pin readings; update() returns True once per debounced press (high -> low)."""

    def __init__(self, initial=True, settle=SETTLE):
        self.settle = settle
        self.stable = initial
        self._candidate = initial
        self._since = 0.0

    def update(self, value, now):
        if value != self._candidate:
            self._candidate = value
            self._since = now
            return False
        if value != self.stable and now - self._since >= self.settle:
            self.stable = value
            return not value      # stable transition to low = press
        return False


class Button:
    def __init__(self, pin_name, on_press):
        import board
        from digitalio import DigitalInOut, Direction, Pull

        self.pin_name = pin_name
        self.on_press = on_press
        self._pin = DigitalInOut(getattr(board, pin_name))
        self._pin.direction = Direction.INPUT
        self._pin.pull = Pull.UP  # harmless alongside the external pull-up
        self._debouncer = Debouncer(initial=self._pin.value)
        self._thread = threading.Thread(target=self._run, name="button", daemon=True)

    def start(self):
        self._thread.start()
        log.info("button on %s ready", self.pin_name)
        return self

    def _run(self):
        while True:
            if self._debouncer.update(self._pin.value, time.monotonic()):
                log.info("button pressed")
                try:
                    self.on_press()
                except Exception:
                    log.exception("button handler failed")
            time.sleep(POLL)


def start_button(pin_name, on_press):
    """Start the button thread, or return None if disabled / GPIO unavailable."""
    if not pin_name:
        log.info("button disabled (button_pin = None)")
        return None
    try:
        return Button(pin_name, on_press).start()
    except (ImportError, NotImplementedError, RuntimeError, AttributeError) as exc:
        log.warning("button not available (%s); use POST /api/button to simulate", exc)
        return None
