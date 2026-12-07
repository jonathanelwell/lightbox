"""Physical show button: active-low input (pulled up, pressed = low), filtered in software.

Two filters, both set on the Settings page:
- debounce: the pin must hold a new level for button_debounce_ms before it counts as changed;
- minimum press: the press only counts (starts/stops a show) once the pin has stayed low for
  button_min_press_ms. It fires while the button is still held, so the show reacts straight away.

Every press that gets past the debounce is written to the button press log with how long it was
held, so wiring problems show up. Low blips shorter than the debounce are only counted
("glitches"), because a noisy wire could produce thousands a minute.
"""

import logging
import threading
import time

from .store import local_iso

log = logging.getLogger(__name__)

POLL = 0.005        # seconds between pin reads
STUCK_S = 30.0      # held longer than this: log it as stuck (shorted wire?)
SETTINGS_EVERY = 1.0


class PressDetector:
    """Pure press logic. Feed raw pin readings (True = high = released) with a monotonic time.

    update() returns a list of events, each (kind, press):
      "fire"    the press has been held for min_press_ms: act on it (once per press)
      "stuck"   held for STUCK_S (once per press)
      "release" the press ended; press["duration"] is how long it was held (s)
    press is a dict: {start, fired, duration}. Times are the update() clock.
    """

    def __init__(self, debounce_ms=30, min_press_ms=100, initial=True):
        self.debounce = debounce_ms / 1000.0
        self.min_press = min_press_ms / 1000.0
        self.stable = initial
        self._candidate = initial
        self._since = 0.0
        self.press = None
        self.glitches = 0            # low blips that never got past the debounce, since startup
        self._glitches_unlogged = 0

    def configure(self, debounce_ms, min_press_ms):
        self.debounce = debounce_ms / 1000.0
        self.min_press = min_press_ms / 1000.0

    @property
    def idle(self):
        return self.stable and self._candidate and self.press is None

    def take_glitches(self):
        """Glitches since the last call (for the next log entry)."""
        n, self._glitches_unlogged = self._glitches_unlogged, 0
        return n

    def update(self, value, now):
        events = []
        if value != self._candidate:
            if not self._candidate and self.stable:
                self.glitches += 1           # a low blip that ended before the debounce
                self._glitches_unlogged += 1
            self._candidate = value
            self._since = now
        elif value != self.stable and now - self._since >= self.debounce:
            self.stable = value
            if not value:
                self.press = {"start": self._since, "fired": False, "stuck": False, "duration": None}
            elif self.press is not None:
                press, self.press = self.press, None
                press["duration"] = self._since - press["start"]
                events.append(("release", press))
                return events

        press = self.press
        if press is not None:
            # Held time stops counting once a release has started (pin high, still debouncing).
            held = (now if not self._candidate else self._since) - press["start"]
            if not press["fired"] and held >= self.min_press:
                press["fired"] = True
                events.append(("fire", press))
            if not press["stuck"] and held >= STUCK_S:
                press["stuck"] = True
                events.append(("stuck", press))
        return events


class Button:
    def __init__(self, pin_name, on_press, store):
        import board
        from digitalio import DigitalInOut, Direction, Pull

        self.pin_name = pin_name
        self.on_press = on_press
        self.store = store
        self._pin = DigitalInOut(getattr(board, pin_name))
        self._pin.direction = Direction.INPUT
        self._pin.pull = Pull.UP  # harmless alongside the external pull-up
        self._detector = PressDetector(initial=self._pin.value)
        self._load_settings()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="button", daemon=True)

    def start(self):
        self._thread.start()
        log.info("button on %s ready (debounce %d ms, min press %d ms)",
                 self.pin_name, self._detector.debounce * 1000, self._detector.min_press * 1000)
        return self

    def state(self):
        d = self._detector
        return {"down": not d.stable, "glitches": d.glitches,
                "debounce_ms": round(d.debounce * 1000), "min_press_ms": round(d.min_press * 1000)}

    def _load_settings(self):
        try:
            s = self.store.get_settings()
            self._detector.configure(s["button_debounce_ms"], s["button_min_press_ms"])
        except Exception:
            log.exception("couldn't read button settings")

    def _run(self):
        next_settings = time.monotonic() + SETTINGS_EVERY
        while True:
            now = time.monotonic()
            try:
                events = self._detector.update(self._pin.value, now)
            except Exception:
                log.exception("button read failed")
                events = []
            for kind, press in events:
                if kind == "fire":
                    # Run the show logic off this thread: stopping a show can take a moment,
                    # and the pin must keep being watched to time the press properly.
                    threading.Thread(target=self._fire, args=(press,), name="button-press",
                                     daemon=True).start()
                elif kind == "stuck":
                    log.warning("button held for %.0f s: stuck or shorted?", now - press["start"])
                    self._write(press, stuck=True, duration=now - press["start"])
                else:
                    self._released(press)
            if self._detector.idle and now >= next_settings:
                self._load_settings()
                next_settings = now + SETTINGS_EVERY
            time.sleep(POLL)

    def _fire(self, press):
        log.info("button pressed")
        try:
            result = self.on_press()
        except Exception:
            log.exception("button handler failed")
            result = "error"
        with self._lock:
            press["result"] = result
            done = press["duration"] is not None and not press.get("logged")
            if done:
                press["logged"] = True
        if done:
            self._write(press)

    def _released(self, press):
        log.info("button released after %d ms%s", press["duration"] * 1000,
                 "" if press["fired"] else " (too short, ignored)")
        with self._lock:
            # A counted press is logged once the show logic has answered (see _fire).
            done = not press["fired"] or "result" in press
            if done:
                press["logged"] = True
        if done:
            self._write(press)

    def _write(self, press, stuck=False, duration=None):
        held = press["duration"] if duration is None else duration
        wall_start = time.time() - (time.monotonic() - press["start"])
        entry = {
            "at": local_iso(wall_start, ms=True),
            "duration_ms": int(round(held * 1000)),
            "counted": press["fired"],
            "result": press.get("result") if press["fired"] else "too_short",
            "glitches_before": self._detector.take_glitches(),
            "source": "button",
        }
        if stuck:
            entry["stuck"] = True
        try:
            self.store.log_press(entry)
        except Exception:
            log.exception("couldn't write the button press log")


def start_button(pin_name, on_press, store):
    """Start the button thread, or return None if disabled / GPIO unavailable."""
    if not pin_name:
        log.info("button disabled (button_pin = None)")
        return None
    try:
        return Button(pin_name, on_press, store).start()
    except (ImportError, NotImplementedError, RuntimeError, AttributeError) as exc:
        log.warning("button not available (%s); use POST /api/button to simulate", exc)
        return None
