"""JSON file storage for settings, songs, waveform peaks and sequences."""

import json
import os
import shutil
import threading
import time
import uuid

from .hardware import CHANNEL_COUNT

AUDIO_EXTENSIONS = {".mp3", ".wav", ".ogg", ".oga", ".flac", ".m4a", ".aac"}

DEFAULT_SETTINGS = {
    "channels": {str(ch): "Channel %d" % ch for ch in range(1, CHANNEL_COUNT + 1)},
    "audio_latency_ms": 0,
}

MAX_NAME_LEN = 40
MAX_TITLE_LEN = 120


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

    # ---------- settings ----------
    def _settings_path(self):
        return os.path.join(self.data_dir, "settings.json")

    def get_settings(self):
        with self._lock:
            stored = _read_json(self._settings_path(), {}) or {}
        settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        settings["channels"].update(
            {k: v for k, v in stored.get("channels", {}).items() if k in settings["channels"]})
        if isinstance(stored.get("audio_latency_ms"), (int, float)):
            settings["audio_latency_ms"] = stored["audio_latency_ms"]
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
            _write_json(self._settings_path(), settings)
            return settings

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
                songs.append(meta)
        songs.sort(key=lambda s: s.get("title", "").lower())
        return songs

    def get_song(self, song_id):
        meta = _read_json(os.path.join(self._song_dir(song_id), "song.json"))
        if not meta:
            raise NotFound(song_id)
        return meta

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
        return meta

    def update_song(self, song_id, patch):
        with self._lock:
            meta = self.get_song(song_id)
            if "title" in patch:
                title = patch["title"]
                if not isinstance(title, str) or not title.strip():
                    raise Invalid("title must be non-empty text")
                meta["title"] = title.strip()[:MAX_TITLE_LEN]
            _write_json(os.path.join(self._song_dir(song_id), "song.json"), meta)
            return meta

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
