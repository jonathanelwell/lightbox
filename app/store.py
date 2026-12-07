"""JSON file storage for settings, songs, waveform peaks and sequences."""

import datetime
import json
import os
import re
import shutil
import threading
import time
import uuid

from .hardware import CHANNEL_COUNT

AUDIO_EXTENSIONS = {".mp3", ".wav", ".ogg", ".oga", ".flac", ".m4a", ".aac"}

DEFAULT_SETTINGS = {
    "channels": {str(ch): "Channel %d" % ch for ch in range(1, CHANNEL_COUNT + 1)},
    "audio_latency_ms": 0,
    "button_lockout_s": 10,
    # Show button filtering: the pin must hold a new level for button_debounce_ms before it
    # counts as changed, and stay pressed for button_min_press_ms before the press counts.
    "button_debounce_ms": 30,
    "button_min_press_ms": 100,
    # Per-channel lead time: positive = switch the relay ON this many ms early, to make up
    # for lights that are slow to come on. Off edges are not moved.
    "channel_offsets_ms": {str(ch): 0 for ch in range(1, CHANNEL_COUNT + 1)},
    # Master output volume 0-100, applied to the ALSA mixer at startup. None = leave it alone.
    "volume": None,
    # Lights after a show ends (finished or stopped): "restore" = as they were before the
    # show started, "on" = all on, "off" = all off.
    "after_show": "off",
    # Quiet hours: the show button can't start a show between start and end (Pi local time,
    # "HH:MM"). end earlier than start means the window runs past midnight.
    "quiet_hours": {"enabled": False, "start": "22:00", "end": "07:00"},
}
AFTER_SHOW_MODES = ("restore", "on", "off")
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_CHANNEL_OFFSET_MS = 2000

PLAY_LOG_MAX_BYTES = 2 * 1024 * 1024     # about 8,000 plays
PLAY_LOG_KEEP = 5000
PRESS_LOG_MAX_BYTES = 1024 * 1024        # about 7,000 presses
PRESS_LOG_KEEP = 5000
BUTTON_LIMITS_MS = {"button_debounce_ms": (5, 200), "button_min_press_ms": (0, 3000)}

MAX_NAME_LEN = 40
MAX_TITLE_LEN = 120

MIN_PLAY_LENGTH = 1.0     # shortest a trimmed song may be (s)
MAX_FADE = 10.0           # longest fade in/out (s)


class NotFound(Exception):
    pass


class Invalid(ValueError):
    pass


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    os.replace(tmp, path)


def _read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def local_iso(ts=None, ms=False):
    """Local time with UTC offset, e.g. 2026-12-06T19:04:12-05:00 (epoch ts, default now)."""
    dt = datetime.datetime.fromtimestamp(time.time() if ts is None else ts).astimezone()
    return dt.isoformat(timespec="milliseconds" if ms else "seconds")


def play_window(meta):
    """(start, end) in seconds of the audio file: the part that plays after trimming."""
    duration = float(meta["duration"])
    start = min(float(meta.get("trim_start") or 0.0), duration)
    end = meta.get("trim_end")
    end = duration if end is None else max(start, min(float(end), duration))
    return start, end


def _with_length(meta):
    start, end = play_window(meta)
    meta["length"] = round(end - start, 3)      # derived, never stored
    return meta


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Invalid("%s must be a number" % name)
    return float(value)


def empty_sequence():
    return {
        "version": 1,
        "bpm": None,
        "beat_offset": 0,
        "subdivision": 4,
        "channels": {str(ch): [] for ch in range(1, CHANNEL_COUNT + 1)},
    }


def _merge_intervals(intervals):
    out = []
    for start, end in sorted(intervals):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def validate_sequence(data, duration_ms):
    """Return a cleaned copy of a sequence, or raise Invalid."""
    if not isinstance(data, dict):
        raise Invalid("sequence must be an object")
    seq = empty_sequence()

    bpm = data.get("bpm")
    if bpm is not None:
        if not isinstance(bpm, (int, float)) or not 20 <= bpm <= 400:
            raise Invalid("bpm must be between 20 and 400")
        seq["bpm"] = float(bpm)
    offset = data.get("beat_offset", 0)
    if not isinstance(offset, (int, float)) or abs(offset) > 600000:
        raise Invalid("beat_offset must be a number of milliseconds")
    seq["beat_offset"] = float(offset)
    sub = data.get("subdivision", 4)
    if sub not in (1, 2, 4, 8, 16):
        raise Invalid("subdivision must be 1, 2, 4, 8 or 16")
    seq["subdivision"] = sub

    channels = data.get("channels", {})
    if not isinstance(channels, dict):
        raise Invalid("channels must be an object")
    limit = duration_ms + 1000
    for key, intervals in channels.items():
        if key not in seq["channels"]:
            raise Invalid("unknown channel %r" % key)
        if not isinstance(intervals, list):
            raise Invalid("channel %s must be a list" % key)
        clean = []
        for item in intervals:
            if (not isinstance(item, list) or len(item) != 2
                    or not all(isinstance(v, (int, float)) for v in item)):
                raise Invalid("intervals must be [start_ms, end_ms]")
            start, end = int(round(item[0])), int(round(item[1]))
            if not 0 <= start < end <= limit:
                raise Invalid("interval %r out of range" % (item,))
            clean.append([start, end])
        seq["channels"][key] = _merge_intervals(clean)
    return seq


class Store:
    def __init__(self, data_dir):
        self.data_dir = os.path.abspath(data_dir)
        self.songs_dir = os.path.join(self.data_dir, "songs")
        os.makedirs(self.songs_dir, exist_ok=True)
        self._lock = threading.RLock()
        self.presses_logged = 0     # bumps on every button press entry; the UI watches it

    # ---------- settings ----------
    def _settings_path(self):
        return os.path.join(self.data_dir, "settings.json")

    def get_settings(self):
        with self._lock:
            stored = _read_json(self._settings_path(), {}) or {}
        settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        settings["channels"].update(
            {k: v for k, v in stored.get("channels", {}).items() if k in settings["channels"]})
        for key in ("audio_latency_ms", "button_lockout_s"):
            if isinstance(stored.get(key), (int, float)):
                settings[key] = stored[key]
        for key, (lo, hi) in BUTTON_LIMITS_MS.items():
            v = stored.get(key)
            if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
                settings[key] = v
        offsets = stored.get("channel_offsets_ms")
        if isinstance(offsets, dict):
            settings["channel_offsets_ms"].update(
                {k: v for k, v in offsets.items()
                 if k in settings["channel_offsets_ms"] and isinstance(v, (int, float))})
        vol = stored.get("volume")
        if isinstance(vol, int) and not isinstance(vol, bool) and 0 <= vol <= 100:
            settings["volume"] = vol
        if stored.get("after_show") in AFTER_SHOW_MODES:
            settings["after_show"] = stored["after_show"]
        quiet = stored.get("quiet_hours")
        if isinstance(quiet, dict):
            if isinstance(quiet.get("enabled"), bool):
                settings["quiet_hours"]["enabled"] = quiet["enabled"]
            for key in ("start", "end"):
                if isinstance(quiet.get(key), str) and _HHMM.match(quiet[key]):
                    settings["quiet_hours"][key] = quiet[key]
        return settings

    def update_settings(self, patch):
        if not isinstance(patch, dict):
            raise Invalid("settings must be an object")
        with self._lock:
            settings = self.get_settings()
            if "channels" in patch:
                names = patch["channels"]
                if not isinstance(names, dict):
                    raise Invalid("channels must be an object")
                for key, name in names.items():
                    if key not in settings["channels"]:
                        raise Invalid("unknown channel %r" % key)
                    if not isinstance(name, str) or not name.strip():
                        raise Invalid("channel names must be non-empty text")
                    settings["channels"][key] = name.strip()[:MAX_NAME_LEN]
            if "audio_latency_ms" in patch:
                lat = patch["audio_latency_ms"]
                if not isinstance(lat, (int, float)) or not -2000 <= lat <= 2000:
                    raise Invalid("audio_latency_ms must be between -2000 and 2000")
                settings["audio_latency_ms"] = int(lat)
            if "button_lockout_s" in patch:
                lock = patch["button_lockout_s"]
                if not isinstance(lock, (int, float)) or not 0 <= lock <= 600:
                    raise Invalid("button_lockout_s must be between 0 and 600")
                settings["button_lockout_s"] = lock
            for key, (lo, hi) in BUTTON_LIMITS_MS.items():
                if key in patch:
                    v = patch[key]
                    if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
                        raise Invalid("%s must be between %d and %d" % (key, lo, hi))
                    settings[key] = int(round(v))
            if "channel_offsets_ms" in patch:
                offsets = patch["channel_offsets_ms"]
                if not isinstance(offsets, dict):
                    raise Invalid("channel_offsets_ms must be an object")
                for key, off in offsets.items():
                    if key not in settings["channel_offsets_ms"]:
                        raise Invalid("unknown channel %r" % key)
                    if (not isinstance(off, (int, float)) or isinstance(off, bool)
                            or not -MAX_CHANNEL_OFFSET_MS <= off <= MAX_CHANNEL_OFFSET_MS):
                        raise Invalid("channel offsets must be between -%d and %d ms"
                                      % (MAX_CHANNEL_OFFSET_MS, MAX_CHANNEL_OFFSET_MS))
                    settings["channel_offsets_ms"][key] = int(off)
            if "volume" in patch:
                vol = patch["volume"]
                if vol is not None and (not isinstance(vol, (int, float)) or isinstance(vol, bool)
                                        or not 0 <= vol <= 100):
                    raise Invalid("volume must be between 0 and 100")
                settings["volume"] = None if vol is None else int(round(vol))
            if "after_show" in patch:
                if patch["after_show"] not in AFTER_SHOW_MODES:
                    raise Invalid("after_show must be one of: %s" % ", ".join(AFTER_SHOW_MODES))
                settings["after_show"] = patch["after_show"]
            if "quiet_hours" in patch:
                quiet = patch["quiet_hours"]
                if not isinstance(quiet, dict):
                    raise Invalid("quiet_hours must be an object")
                merged = dict(settings["quiet_hours"])
                for key, value in quiet.items():
                    if key == "enabled":
                        if not isinstance(value, bool):
                            raise Invalid("quiet_hours.enabled must be true or false")
                    elif key in ("start", "end"):
                        if not isinstance(value, str) or not _HHMM.match(value):
                            raise Invalid("quiet hours times must be HH:MM (24-hour)")
                    else:
                        raise Invalid("unknown quiet_hours field %r" % key)
                    merged[key] = value
                if merged["enabled"] and merged["start"] == merged["end"]:
                    raise Invalid("quiet hours start and end can't be the same time")
                settings["quiet_hours"] = merged
            _write_json(self._settings_path(), settings)
            return settings

    # ---------- logs (JSON lines) ----------
    # One JSON object per line, oldest first. Trimmed to the newest `keep` entries once the
    # file grows past `max_bytes`.
    def _append_jsonl(self, path, entry, max_bytes, keep):
        line = json.dumps(entry, separators=(",", ":")) + "\n"
        with self._lock:
            with open(path, "ab") as f:
                # If a power cut left a half-written last line, end it so this entry stays intact.
                if f.tell() > 0:
                    with open(path, "rb") as r:
                        r.seek(-1, os.SEEK_END)
                        if r.read(1) != b"\n":
                            line = "\n" + line
                f.write(line.encode("utf-8"))
            if os.path.getsize(path) > max_bytes:
                with open(path, "r", encoding="utf-8") as f:
                    lines = f.readlines()[-keep:]
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.writelines(lines)
                os.replace(tmp, path)

    def _read_jsonl(self, path, limit=None):
        """-> (entries newest first, total count)."""
        with self._lock:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    lines = f.readlines()
            except FileNotFoundError:
                lines = []
        entries = []
        for line in reversed(lines):
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue                    # a torn last line after a power cut
            if limit and len(entries) >= limit:
                break
        return entries, len(lines)

    def _remove(self, path):
        with self._lock:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass

    # play log: one entry per show (see ShowPlayer._log_play)
    def _plays_path(self):
        return os.path.join(self.data_dir, "plays.jsonl")

    def log_play(self, entry):
        self._append_jsonl(self._plays_path(), entry, PLAY_LOG_MAX_BYTES, PLAY_LOG_KEEP)

    def get_plays(self, limit=None):
        return self._read_jsonl(self._plays_path(), limit)

    def clear_plays(self):
        self._remove(self._plays_path())

    # button press log: one entry per press of the show button (see app/button.py)
    def _presses_path(self):
        return os.path.join(self.data_dir, "button_presses.jsonl")

    def log_press(self, entry):
        self._append_jsonl(self._presses_path(), entry, PRESS_LOG_MAX_BYTES, PRESS_LOG_KEEP)
        self.presses_logged += 1

    def get_presses(self, limit=None):
        return self._read_jsonl(self._presses_path(), limit)

    def clear_presses(self):
        self._remove(self._presses_path())

    # ---------- show queue ----------
    # queue.json: {"items": [{"id", "enabled"}], "next": id}. The item order is the
    # library order; the button plays `next` (or the next enabled song after it).
    def _queue_path(self):
        return os.path.join(self.data_dir, "queue.json")

    def _load_queue(self, songs):
        """Stored queue reconciled with the songs on disk (new uploads appended, deleted dropped)."""
        stored = _read_json(self._queue_path(), {}) or {}
        items, seen = [], set()
        for item in stored.get("items", []):
            sid = item.get("id") if isinstance(item, dict) else None
            if sid in songs and sid not in seen:
                items.append({"id": sid, "enabled": bool(item.get("enabled", True))})
                seen.add(sid)
        for song in sorted(songs.values(), key=lambda s: (s.get("created", 0), s.get("title", "").lower())):
            if song["id"] not in seen:
                items.append({"id": song["id"], "enabled": True})
        nxt = stored.get("next")
        if nxt not in songs:
            nxt = items[0]["id"] if items else None
        return {"items": items, "next": nxt}

    def _songs_by_id(self):
        return {s["id"]: s for s in self.list_songs()}

    def get_queue(self):
        """Queue for the UI: songs in queue order with an `enabled` flag."""
        with self._lock:
            songs = self._songs_by_id()
            q = self._load_queue(songs)
        items = [dict(songs[i["id"]], enabled=i["enabled"]) for i in q["items"]]
        return {"items": items, "next": self._resolve_next(q)}

    def set_queue(self, order, enabled):
        with self._lock:
            songs = self._songs_by_id()
            q = self._load_queue(songs)
            if order is not None:
                if not isinstance(order, list) or sorted(order) != sorted(songs):
                    raise Invalid("order must list every song id exactly once")
                flags = {i["id"]: i["enabled"] for i in q["items"]}
                q["items"] = [{"id": sid, "enabled": flags.get(sid, True)} for sid in order]
            if enabled is not None:
                if not isinstance(enabled, dict):
                    raise Invalid("enabled must be an object")
                for item in q["items"]:
                    if item["id"] in enabled:
                        item["enabled"] = bool(enabled[item["id"]])
            _write_json(self._queue_path(), q)
        return self.get_queue()

    def set_queue_next(self, song_id):
        with self._lock:
            songs = self._songs_by_id()
            if song_id not in songs:
                raise NotFound(song_id)
            q = self._load_queue(songs)
            q["next"] = song_id
            _write_json(self._queue_path(), q)
        return self.get_queue()

    @staticmethod
    def _enabled_from(q, start_idx):
        """First enabled id at or after start_idx, wrapping round; None if none are enabled."""
        items = q["items"]
        for k in range(len(items)):
            item = items[(start_idx + k) % len(items)]
            if item["enabled"]:
                return item["id"]
        return None

    @classmethod
    def _resolve_next(cls, q):
        ids = [i["id"] for i in q["items"]]
        if not ids:
            return None
        return cls._enabled_from(q, ids.index(q["next"]) if q["next"] in ids else 0)

    def next_in_queue(self):
        """Id of the song the next button press should play, or None."""
        with self._lock:
            return self._resolve_next(self._load_queue(self._songs_by_id()))

    def advance_queue(self, after_id):
        """Point the queue at the enabled song after `after_id` (wrapping round)."""
        with self._lock:
            q = self._load_queue(self._songs_by_id())
            ids = [i["id"] for i in q["items"]]
            if after_id in ids:
                nxt = self._enabled_from(q, ids.index(after_id) + 1)
                q["next"] = nxt or after_id
                _write_json(self._queue_path(), q)

    # ---------- songs ----------
    def _song_dir(self, song_id):
        # IDs are generated by us (hex); reject anything else so paths stay inside songs_dir.
        if not isinstance(song_id, str) or not song_id.isalnum():
            raise NotFound(song_id)
        path = os.path.join(self.songs_dir, song_id)
        if not os.path.isdir(path):
            raise NotFound(song_id)
        return path

    def list_songs(self):
        songs = []
        for name in os.listdir(self.songs_dir):
            meta = _read_json(os.path.join(self.songs_dir, name, "song.json"))
            if meta:
                songs.append(_with_length(meta))
        songs.sort(key=lambda s: s.get("title", "").lower())
        return songs

    def get_song(self, song_id):
        meta = _read_json(os.path.join(self._song_dir(song_id), "song.json"))
        if not meta:
            raise NotFound(song_id)
        return _with_length(meta)

    def add_song(self, file_storage, title, duration, peaks):
        filename = file_storage.filename or ""
        ext = os.path.splitext(filename)[1].lower()
        if ext not in AUDIO_EXTENSIONS:
            raise Invalid("unsupported file type %r" % ext)
        try:
            duration = float(duration)
        except (TypeError, ValueError):
            raise Invalid("duration is required")
        if not 0 < duration < 3600:
            raise Invalid("duration out of range")
        if not isinstance(peaks, dict) or not isinstance(peaks.get("data"), list):
            raise Invalid("peaks are required")
        title = (title or os.path.splitext(os.path.basename(filename))[0] or "Untitled").strip()

        song_id = uuid.uuid4().hex[:12]
        path = os.path.join(self.songs_dir, song_id)
        os.makedirs(path)
        try:
            audio_name = "audio" + ext
            file_storage.save(os.path.join(path, audio_name))
            _write_json(os.path.join(path, "peaks.json"), peaks)
            _write_json(os.path.join(path, "sequence.json"), empty_sequence())
            meta = {
                "id": song_id,
                "title": title[:MAX_TITLE_LEN],
                "filename": os.path.basename(filename)[:200],
                "audio": audio_name,
                "duration": duration,
                "created": int(time.time()),
            }
            _write_json(os.path.join(path, "song.json"), meta)
        except Exception:
            shutil.rmtree(path, ignore_errors=True)
            raise
        return _with_length(meta)

    def update_song(self, song_id, patch):
        with self._lock:
            meta = self.get_song(song_id)
            if "title" in patch:
                title = patch["title"]
                if not isinstance(title, str) or not title.strip():
                    raise Invalid("title must be non-empty text")
                meta["title"] = title.strip()[:MAX_TITLE_LEN]
            self._apply_trim(meta, patch)
            meta.pop("length", None)
            _write_json(os.path.join(self._song_dir(song_id), "song.json"), meta)
            return _with_length(meta)

    @staticmethod
    def _apply_trim(meta, patch):
        """Trim (start/end, s, in audio-file time) and fades. The audio file is never changed."""
        keys = ("trim_start", "trim_end", "fade_in", "fade_out")
        if not any(k in patch for k in keys):
            return
        duration = float(meta["duration"])
        start = meta.get("trim_start") or 0.0
        end = meta.get("trim_end")
        if "trim_start" in patch:
            start = _number(patch["trim_start"], "trim_start")
        if "trim_end" in patch:
            end = None if patch["trim_end"] is None else _number(patch["trim_end"], "trim_end")
        if end is not None and end >= duration - 0.005:
            end = None                                  # up to the end of the file
        stop = duration if end is None else end
        if start < 0 or start >= duration:
            raise Invalid("trim start must be between 0 and the song's length")
        if end is not None and end <= 0:
            raise Invalid("trim end must be after the start of the song")
        if stop - start < MIN_PLAY_LENGTH:
            raise Invalid("the trimmed song must be at least %g s long" % MIN_PLAY_LENGTH)
        fades = {}
        for k in ("fade_in", "fade_out"):
            v = _number(patch[k], k) if k in patch else float(meta.get(k) or 0.0)
            if not 0 <= v <= MAX_FADE:
                raise Invalid("%s must be 0-%g s" % (k.replace("_", " "), MAX_FADE))
            fades[k] = round(v, 2)
        if fades["fade_in"] + fades["fade_out"] > stop - start:
            raise Invalid("the fades are longer than the trimmed song")
        meta["trim_start"] = round(start, 3)
        meta["trim_end"] = None if end is None else round(end, 3)
        meta.update(fades)

    def delete_song(self, song_id):
        shutil.rmtree(self._song_dir(song_id))

    def audio_path(self, song_id):
        meta = self.get_song(song_id)
        return os.path.join(self._song_dir(song_id), meta["audio"])

    def peaks_path(self, song_id):
        return os.path.join(self._song_dir(song_id), "peaks.json")

    def get_sequence(self, song_id):
        return _read_json(os.path.join(self._song_dir(song_id), "sequence.json"), empty_sequence())

    def save_sequence(self, song_id, data):
        meta = self.get_song(song_id)
        seq = validate_sequence(data, int(meta["duration"] * 1000))
        with self._lock:
            _write_json(os.path.join(self._song_dir(song_id), "sequence.json"), seq)
        return seq
