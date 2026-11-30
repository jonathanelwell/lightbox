"""Show player: plays a song through mpv and switches relays in time with it.

Light timing follows mpv's reported playback position (polled over its JSON IPC
socket and interpolated with the monotonic clock in between), so the relays
track the audio rather than a separate timer. When mpv is not available
(e.g. local development on Windows) the show runs on the monotonic clock with
lights only.
"""

import bisect
import json
import logging
import os
import shutil
import socket
import subprocess
import threading
import time

from .hardware import CHANNEL_COUNT

log = logging.getLogger(__name__)

TICK = 0.005            # scheduler loop period (s)
POLL_INTERVAL = 0.2     # how often to ask mpv for its position (s)
HARD_RESYNC = 0.05      # snap to mpv's clock if we drift further than this (s)
IPC_SOCKET = "/tmp/lightbox-mpv.sock"


def compile_sequence(sequence, offsets_ms=None):
    """-> {channel: (starts, ends)} with times in seconds, sorted, non-overlapping.

    offsets_ms: {"1": ms, ...} per-channel lead. Each ON edge moves this much earlier
    (OFF edges stay put). Blocks that now overlap are merged, and blocks a negative
    offset shrinks to nothing are dropped.
    """
    offsets_ms = offsets_ms or {}
    compiled = {}
    for ch in range(1, CHANNEL_COUNT + 1):
        lead = offsets_ms.get(str(ch), 0) / 1000.0
        merged = []
        for s, e in sorted(sequence.get("channels", {}).get(str(ch), [])):
            s, e = s / 1000.0 - lead, e / 1000.0
            if s >= e:
                continue
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        compiled[ch] = ([s for s, _ in merged], [e for _, e in merged])
    return compiled


def states_at(compiled, t):
    states = {}
    for ch, (starts, ends) in compiled.items():
        i = bisect.bisect_right(starts, t) - 1
        states[ch] = i >= 0 and t < ends[i]
    return states


class MpvIpc:
    """Minimal client for mpv's JSON IPC (Unix socket)."""

    def __init__(self, path, timeout=3.0):
        deadline = time.monotonic() + timeout
        while True:
            try:
                self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self.sock.connect(path)
                break
            except OSError:
                self.sock.close()
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.02)
        self.sock.settimeout(0.5)
        self._buf = b""
        self._next_id = 1

    def get(self, prop):
        req_id = self._next_id
        self._next_id += 1
        msg = {"command": ["get_property", prop], "request_id": req_id}
        self.sock.sendall(json.dumps(msg).encode() + b"\n")
        while True:
            while b"\n" not in self._buf:
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise ConnectionError("mpv closed the IPC socket")
                self._buf += chunk
            line, self._buf = self._buf.split(b"\n", 1)
            reply = json.loads(line)
            if reply.get("request_id") == req_id:  # skip async events
                return reply.get("data") if reply.get("error") == "success" else None

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class ShowPlayer:
    def __init__(self, relays, store, audio_device=None):
        self.relays = relays
        self.store = store
        self.audio_device = audio_device
        self.mpv_path = shutil.which("mpv") if os.name == "posix" else None
        if not self.mpv_path:
            log.warning("mpv not available; shows will run lights only")
        self._lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()
        self._status = {"playing": False}
        self._started = 0.0                     # monotonic time the current show started
        self._button_lock = threading.Lock()

    # ---------- public API ----------
    def play(self, song_id, source="manual"):
        """Start a show. source="queue" (button) also moves the queue on to the next song."""
        song = self.store.get_song(song_id)          # raises NotFound
        sequence = self.store.get_sequence(song_id)
        audio = self.store.audio_path(song_id)
        settings = self.store.get_settings()
        latency = settings["audio_latency_ms"] / 1000.0
        compiled = compile_sequence(sequence, settings["channel_offsets_ms"])
        if source == "queue":
            self.store.advance_queue(song_id)
        with self._lock:
            self._stop_locked()
            self._stop = threading.Event()
            self._started = time.monotonic()
            self._status = {
                "playing": True, "song_id": song_id, "title": song["title"],
                "duration": song["duration"], "position": 0.0, "source": source,
            }
            self._thread = threading.Thread(
                target=self._run, name="show",
                args=(song, compiled, audio, latency, self._stop),
                daemon=True)
            self._thread.start()
        log.info("show started: %s", song["title"])

    def stop(self):
        with self._lock:
            self._stop_locked()

    def button_press(self):
        """Show button: idle -> play next in queue; playing -> stop, once the lockout has passed.

        Returns "started", "stopped", "locked" or "empty".
        """
        with self._button_lock:
            if self._status.get("playing"):
                remaining = self._lockout_remaining()
                if remaining > 0:
                    log.info("button ignored: lockout %.1fs remaining", remaining)
                    return "locked"
                log.info("button: stopping show")
                self.stop()
                return "stopped"
            song_id = self.store.next_in_queue()
            if not song_id:
                log.info("button: queue is empty (no enabled songs)")
                return "empty"
            self.play(song_id, source="queue")
            return "started"

    def _lockout_remaining(self):
        lockout = self.store.get_settings()["button_lockout_s"]
        return max(0.0, lockout - (time.monotonic() - self._started))

    def status(self):
        st = dict(self._status)
        st["channels"] = {str(k): v for k, v in self.relays.state().items()}
        if st.get("playing"):
            st["lockout_remaining"] = round(self._lockout_remaining(), 1)
        nxt = self.store.next_in_queue()
        st["queue_next"] = None
        if nxt:
            try:
                st["queue_next"] = {"id": nxt, "title": self.store.get_song(nxt)["title"]}
            except Exception:
                pass
        return st

    # ---------- internals ----------
    def _stop_locked(self):
        if self._thread and self._thread.is_alive():
            self._stop.set()
            self._thread.join(timeout=3)
        self._thread = None

    def _start_mpv(self, audio):
        try:
            os.unlink(IPC_SOCKET)
        except FileNotFoundError:
            pass
        cmd = [self.mpv_path, "--no-video", "--no-terminal", "--really-quiet",
               "--input-ipc-server=" + IPC_SOCKET]
        if self.audio_device:
            cmd.append("--audio-device=" + self.audio_device)
        cmd.append(audio)
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
        try:
            ipc = MpvIpc(IPC_SOCKET)
        except OSError:
            proc.kill()
            raise
        return proc, ipc

    def _run(self, song, compiled, audio, latency, stop):
        proc = ipc = None
        try:
            if self.mpv_path:
                proc, ipc = self._start_mpv(audio)
            self._loop(song, compiled, latency, stop, proc, ipc)
        except Exception:
            log.exception("show failed")
        finally:
            if ipc:
                ipc.close()
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
            self.relays.set_all(False)
            self._status = {"playing": False}
            log.info("show ended: %s", song["title"])

    def _loop(self, song, compiled, latency, stop, proc, ipc):
        duration = song["duration"]
        anchor_pos = None       # audio position (s) at anchor_mono
        anchor_mono = time.monotonic()
        next_poll = 0.0
        if ipc is None:
            anchor_pos = 0.0    # lights-only: start the clock now

        while not stop.is_set():
            now = time.monotonic()

            if ipc is not None:
                if proc.poll() is not None:
                    break                                   # song finished
                if now >= next_poll:
                    next_poll = now + POLL_INTERVAL
                    try:
                        measured = ipc.get("time-pos")
                    except (OSError, ValueError):
                        measured = None             # mpv busy or exiting; keep interpolating
                    now = time.monotonic()
                    if measured is not None:
                        if anchor_pos is None:
                            anchor_pos, anchor_mono = measured, now
                        else:
                            predicted = anchor_pos + (now - anchor_mono)
                            err = measured - predicted
                            if abs(err) > HARD_RESYNC:
                                anchor_pos, anchor_mono = measured, now
                            else:                           # nudge gently to avoid jitter
                                anchor_pos += err * 0.1
            elif now - anchor_mono >= duration:
                break

            if anchor_pos is not None:
                pos = anchor_pos + (now - anchor_mono)
                self._status["position"] = round(pos, 3)
                self.relays.set_many(states_at(compiled, pos - latency))

            stop.wait(TICK)
