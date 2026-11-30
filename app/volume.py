"""Master output volume through the ALSA mixer (amixer).

Uses amixer's mapped scale (-M), so 0-100 % sounds even across the range instead of
the raw dB-step scale that crams all the audible change into the top few percent.
On the Pi's headphone jack that's card "Headphones", control "Headphone".
Without amixer (local development on Windows) the level is only kept in memory.
"""

import logging
import re
import shutil
import subprocess
import threading

log = logging.getLogger(__name__)

_PCT = re.compile(r"\[(\d+)%\]")


class Volume:
    def __init__(self, card="Headphones", control="Headphone"):
        self.card = card
        self.control = control
        self.amixer = shutil.which("amixer")
        self._lock = threading.Lock()
        self._simulated = 100
        if not self.amixer:
            log.warning("amixer not available; volume is simulated")

    def _run(self, *args):
        cmd = [self.amixer, "-M"]
        if self.card is not None:
            cmd += ["-c", str(self.card)]
        cmd += list(args)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3, check=True).stdout

    def get(self):
        """-> volume 0-100, or None if the mixer can't be read."""
        if not self.amixer:
            return self._simulated
        with self._lock:
            try:
                out = self._run("sget", self.control)
            except (OSError, subprocess.SubprocessError) as exc:
                log.warning("reading volume failed: %s", exc)
                return None
        m = _PCT.search(out)
        return int(m.group(1)) if m else None

    def set(self, level):
        level = max(0, min(100, int(level)))
        if not self.amixer:
            self._simulated = level
            return level
        with self._lock:
            # Make sure the control is unmuted too, otherwise the level does nothing.
            self._run("sset", self.control, "%d%%" % level, "unmute")
        return level

    def status(self):
        return {"volume": self.get(), "simulated": not self.amixer}
