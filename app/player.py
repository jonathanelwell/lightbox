"""Show player: plays a song through mpv and switches relays in time with it.

Light timing follows mpv's reported playback position (polled over its JSON IPC
socket and interpolated with the monotonic clock in between), so the relays
track the audio rather than a separate timer. When mpv is not available
(e.g. local development on Windows) the show runs on the monotonic clock with
lights only.

Trimmed songs play only their window (song trim_start..trim_end, in audio-file time).
Sequences stay in audio-file time; positions reported to the UI and the play log
count from the trim start.
"""

import bisect
import datetime
import json
import logging
import os
import shutil
import socket
import subprocess
import threading
import time

from .hardware import CHANNEL_COUNT
from .store import play_window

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


def mpv_trim_args(song):
    """mpv options that play only the trimmed part of the song, with its fades."""
    start, end = play_window(song)
    args = []
    if start > 0:
        args.append("--start=%.3f" % start)
    if end < float(song["duration"]):
        args.append("--end=%.3f" % end)
    fades = []
    fade_in = float(song.get("fade_in") or 0)
    fade_out = float(song.get("fade_out") or 0)
    # afade times are audio-file timestamps, which mpv keeps after the --start seek.
    if fade_in > 0:
        fades.append("afade=t=in:st=%.3f:d=%.3f" % (start, fade_in))
    if fade_out > 0:
        fades.append("afade=t=out:st=%.3f:d=%.3f" % (end - fade_out, fade_out))
    if fades:
        args.append("--af=lavfi=[%s]" % ",".join(fades))
    return args


def _now_iso():
    """Local time with UTC offset, e.g. 2026-12-06T19:04:12-05:00."""
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def in_quiet_hours(quiet, now):
    """True if datetime `now` (local time) falls inside the quiet-hours window.

    The window includes start and excludes end; an end before start runs past midnight.
    """
    if not quiet.get("enabled"):
        return False
    def minutes(hhmm):
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)
    start, end, t = minutes(quiet["start"]), minutes(quiet["end"]), now.hour * 60 + now.minute
    if start < end:
        return start <= t < end
    if start > end:
        return t >= start or t < end
    return False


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
        self._show = None                       # context of the current show (see play)
        self._plays_logged = 0                  # bumps on every play-log entry; the UI watches it
        self._button_lock = threading.Lock()

    # ---------- public API ----------
    def play(self, song_id, source="manual", trigger=None):
        """Start a show. source="queue" (button) also moves the queue on to the next song.

        trigger (for the play log): "button", "simulated_button" or "web"; defaults from source.
        """
        trigger = trigger or ("button" if source == "queue" else "web")
        song = self.store.get_song(song_id)          # raises NotFound
        sequence = self.store.get_sequence(song_id)
        audio = self.store.audio_path(song_id)
        settings = self.store.get_settings()
        latency = settings["audio_latency_ms"] / 1000.0
        compiled = compile_sequence(sequence, settings["channel_offsets_ms"])
        if source == "queue":
            self.store.advance_queue(song_id)
        with self._lock:
            replacing = self._thread is not None and self._thread.is_alive()
            # "Previous state" means the lights before the first of back-to-back shows,
            # not the mid-show state of the one being replaced.
            before = self._show["before"] if replacing and self._show else self.relays.state()
            self._stop_locked(end_state=False, by="replaced")   # no end-state flash between shows
            self._stop = threading.Event()
            self._show = {
                "before": before, "end_state": True,
                # for the play log
                "started_at": _now_iso(), "trigger": trigger,
                "stopped_by": None, "position": 0.0,
            }
            self._started = time.monotonic()
            self._status = {
                "playing": True, "song_id": song_id, "title": song["title"],
                "duration": song["length"], "position": 0.0, "source": source,
            }
            self._thread = threading.Thread(
                target=self._run, name="show",
                args=(song, compiled, audio, latency, self._stop, self._show),
                daemon=True)
            self._thread.start()
        log.info("show started: %s", song["title"])

    def stop(self, end_state=True, by="web"):
        """Stop the show. end_state=False skips the after-show light state, for callers
        that set the lights themselves straight afterwards (MQTT ON/OFF, all on/off).
        by: who stopped it, for the play log ("web", "button", "mqtt", "relay_test", ...)."""
        with self._lock:
            self._stop_locked(end_state, by)

    def button_press(self, trigger="button"):
        """Show button: idle -> play next in queue; playing -> stop, once the lockout has passed.

        During quiet hours the button can't start a show, but it can still stop one.
        trigger: "button" (the physical one) or "simulated_button" (the web UI), for the play log.
        Returns "started", "stopped", "locked", "empty" or "quiet".
        """
        with self._button_lock:
            if self._status.get("playing"):
                remaining = self._lockout_remaining()
                if remaining > 0:
                    log.info("button ignored: lockout %.1fs remaining", remaining)
                    return "locked"
                log.info("button: stopping show")
                self.stop(by=trigger)
                return "stopped"
            if in_quiet_hours(self.store.get_settings()["quiet_hours"], datetime.datetime.now()):
                log.info("button ignored: quiet hours")
                return "quiet"
            song_id = self.store.next_in_queue()
            if not song_id:
                log.info("button: queue is empty (no enabled songs)")
                return "empty"
            self.play(song_id, source="queue", trigger=trigger)
            return "started"

    def _lockout_remaining(self):
        lockout = self.store.get_settings()["button_lockout_s"]
        return max(0.0, lockout - (time.monotonic() - self._started))

    def status(self):
        st = dict(self._status)
        st["channels"] = {str(k): v for k, v in self.relays.state().items()}
        st["plays_logged"] = self._plays_logged
        if st.get("playing"):
            st["lockout_remaining"] = round(self._lockout_remaining(), 1)
        now = datetime.datetime.now()
        st["clock"] = now.strftime("%H:%M")       # Pi local time, for the quiet-hours UI
        st["quiet_hours"] = in_quiet_hours(self.store.get_settings()["quiet_hours"], now)
        nxt = self.store.next_in_queue()
        st["queue_next"] = None
        if nxt:
            try:
                st["queue_next"] = {"id": nxt, "title": self.store.get_song(nxt)["title"]}
            except Exception:
                pass
        return st

    # ---------- internals ----------
    def _stop_locked(self, end_state=True, by="web"):
        if self._thread and self._thread.is_alive():
            if self._show is not None:
                self._show["end_state"] = end_state
                if self._show["stopped_by"] is None:
                    self._show["stopped_by"] = by
            self._stop.set()
            self._thread.join(timeout=3)
        self._thread = None

    def _start_mpv(self, audio, song):
        try:
            os.unlink(IPC_SOCKET)
        except FileNotFoundError:
            pass
        cmd = [self.mpv_path, "--no-video", "--no-terminal", "--really-quiet",
               "--input-ipc-server=" + IPC_SOCKET]
        if self.audio_device:
            cmd.append("--audio-device=" + self.audio_device)
        cmd += mpv_trim_args(song)
        cmd.append(audio)
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
        try:
            ipc = MpvIpc(IPC_SOCKET)
        except OSError:
            proc.kill()
            raise
        return proc, ipc

    def _apply_end_state(self, show):
        """Set the lights after a show ends (finished, button stop or UI stop)."""
        mode = self.store.get_settings()["after_show"]
        if mode == "restore":
            self.relays.set_many(show["before"])
        else:
            self.relays.set_all(mode == "on")

    def _log_play(self, song, show, result):
        if result == "stopped" and show["stopped_by"] is None:
            show["stopped_by"] = "web"
        played = show["position"]
        length = song["length"]
        if result == "finished":
            if played >= length - 2.0 or not self.mpv_path:
                played = length
            else:
                result = "error"            # mpv quit well before the end of the song
        try:
            self.store.log_play({
                "started_at": show["started_at"],
                "ended_at": _now_iso(),
                "song_id": song["id"],
                "title": song["title"],
                "song_duration": round(length, 1),          # after trimming
                "played": round(max(0.0, min(played, length)), 1),
                "trigger": show["trigger"],
                "result": result,                       # finished | stopped | error
                "stopped_by": show["stopped_by"] if result == "stopped" else None,
            })
            self._plays_logged += 1
        except Exception:
            log.exception("couldn't write the play log")

    def _run(self, song, compiled, audio, latency, stop, show):
        proc = ipc = None
        result = "error"
        try:
            if self.mpv_path:
                proc, ipc = self._start_mpv(audio, song)
            result = "finished" if self._loop(song, compiled, latency, stop, proc, ipc, show) else "stopped"
        except Exception:
            log.exception("show failed")
        finally:
            self._log_play(song, show, result)
            if ipc:
                ipc.close()
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
            if show["end_state"]:
                try:
                    self._apply_end_state(show)
                except Exception:
                    log.exception("after-show light state failed; switching all off")
                    self.relays.set_all(False)
            if self._show is show:
                self._status = {"playing": False}
            log.info("show ended: %s", song["title"])

    def _loop(self, song, compiled, latency, stop, proc, ipc, show):
        """Run the show. Returns True if the song played to the end, False if stopped.

        Positions here are audio-file time, like the sequence; the trim start is 0 for the UI.
        """
        start, end = play_window(song)
        anchor_pos = None       # audio position (s) at anchor_mono
        anchor_mono = time.monotonic()
        next_poll = 0.0
        if ipc is None:
            anchor_pos = start  # lights-only: start the clock now

        while not stop.is_set():
            now = time.monotonic()

            if ipc is not None:
                if proc.poll() is not None:
                    return True                             # song finished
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
            elif anchor_pos + (now - anchor_mono) >= end:
                return True

            if anchor_pos is not None:
                pos = anchor_pos + (now - anchor_mono)
                show["position"] = pos - start
                self._status["position"] = round(max(0.0, pos - start), 3)
                self.relays.set_many(states_at(compiled, pos - latency))

            stop.wait(TICK)
        return False
