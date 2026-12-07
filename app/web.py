"""Flask app: REST API under /api and the built Svelte UI (web/dist) at /."""

import json
import logging
import os
import subprocess

from flask import Flask, abort, jsonify, request, send_file, send_from_directory

from .hardware import CHANNEL_COUNT
from .store import Invalid, NotFound, local_iso

log = logging.getLogger(__name__)

STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "dist")
MAX_UPLOAD_BYTES = 60 * 1024 * 1024


def create_app(store, relays, player, volume=None, button=None):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES

    @app.errorhandler(NotFound)
    def _not_found(exc):
        return jsonify(error="not found"), 404

    @app.errorhandler(Invalid)
    def _invalid(exc):
        return jsonify(error=str(exc)), 400

    @app.errorhandler(413)
    def _too_large(exc):
        return jsonify(error="file too large (max %d MB)" % (MAX_UPLOAD_BYTES // 1024 // 1024)), 413

    def body():
        data = request.get_json(silent=True)
        if data is None:
            raise Invalid("expected a JSON body")
        return data

    # ---------- settings ----------
    @app.get("/api/settings")
    def get_settings():
        return jsonify(store.get_settings())

    @app.put("/api/settings")
    def put_settings():
        return jsonify(store.update_settings(body()))

    # ---------- master volume ----------
    @app.get("/api/volume")
    def get_volume():
        if volume is None:
            return jsonify(volume=None, simulated=True)
        return jsonify(volume.status())

    @app.put("/api/volume")
    def put_volume():
        if volume is None:
            raise Invalid("volume control not available")
        level = body().get("volume")
        if not isinstance(level, (int, float)) or isinstance(level, bool) or not 0 <= level <= 100:
            raise Invalid("volume must be between 0 and 100")
        try:
            level = volume.set(level)
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("setting volume failed: %s", exc)
            return jsonify(error="couldn't set the mixer volume"), 500
        store.update_settings({"volume": level})
        return jsonify(volume.status())

    # ---------- songs ----------
    @app.get("/api/songs")
    def list_songs():
        return jsonify(store.list_songs())

    @app.post("/api/songs")
    def upload_song():
        audio = request.files.get("file")
        peaks_file = request.files.get("peaks")
        if audio is None or peaks_file is None:
            raise Invalid("file and peaks are required")
        try:
            peaks = json.load(peaks_file.stream)
        except ValueError:
            raise Invalid("peaks must be JSON")
        meta = store.add_song(audio, request.form.get("title"), request.form.get("duration"), peaks)
        log.info("uploaded song %s (%s)", meta["id"], meta["title"])
        return jsonify(meta), 201

    @app.get("/api/songs/<song_id>")
    def get_song(song_id):
        return jsonify(store.get_song(song_id))

    @app.patch("/api/songs/<song_id>")
    def patch_song(song_id):
        return jsonify(store.update_song(song_id, body()))

    @app.delete("/api/songs/<song_id>")
    def delete_song(song_id):
        if player.status().get("song_id") == song_id:
            player.stop(by="song_deleted")
        store.delete_song(song_id)
        return "", 204

    @app.get("/api/songs/<song_id>/audio")
    def song_audio(song_id):
        return send_file(store.audio_path(song_id), conditional=True, max_age=0)

    @app.get("/api/songs/<song_id>/peaks")
    def song_peaks(song_id):
        return send_file(store.peaks_path(song_id), mimetype="application/json", max_age=0)

    @app.get("/api/songs/<song_id>/sequence")
    def get_sequence(song_id):
        return jsonify(store.get_sequence(song_id))

    @app.put("/api/songs/<song_id>/sequence")
    def put_sequence(song_id):
        return jsonify(store.save_sequence(song_id, body()))

    # ---------- show & lights ----------
    @app.post("/api/show/play")
    def show_play():
        player.play(body().get("song_id"))
        return jsonify(player.status())

    @app.post("/api/show/stop")
    def show_stop():
        player.stop(by="web")
        return jsonify(player.status())

    def button_state():
        st = button.state() if button else {"down": None, "glitches": None}
        st["presses_logged"] = store.presses_logged
        return st

    @app.get("/api/show/status")
    def show_status():
        st = player.status()
        st["button"] = button_state()
        return jsonify(st)

    # ---------- queue & button ----------
    @app.get("/api/queue")
    def get_queue():
        return jsonify(store.get_queue())

    @app.put("/api/queue")
    def put_queue():
        data = body()
        return jsonify(store.set_queue(data.get("order"), data.get("enabled")))

    @app.post("/api/queue/next")
    def queue_next():
        return jsonify(store.set_queue_next(body().get("song_id")))

    @app.post("/api/button")
    def simulate_button():
        result = player.button_press(trigger="simulated_button")
        store.log_press({"at": local_iso(ms=True), "duration_ms": None, "counted": True,
                         "result": result, "glitches_before": 0, "source": "simulated"})
        return jsonify(result=result, status=player.status())

    # ---------- play log ----------
    @app.get("/api/plays")
    def get_plays():
        limit = request.args.get("limit", default=500, type=int)
        plays, total = store.get_plays(max(1, min(limit, 10000)))
        return jsonify(plays=plays, total=total)

    @app.get("/api/plays.csv")
    def plays_csv():
        import csv
        import io
        plays, _ = store.get_plays()
        out = io.StringIO()
        fields = ["started_at", "ended_at", "title", "trigger", "result", "stopped_by",
                  "played", "song_duration", "song_id"]
        writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(plays)
        return app.response_class(out.getvalue(), mimetype="text/csv", headers={
            "Content-Disposition": "attachment; filename=lightbox-plays.csv"})

    @app.delete("/api/plays")
    def clear_plays():
        store.clear_plays()
        return "", 204

    # ---------- button press log ----------
    @app.get("/api/button/presses")
    def get_presses():
        limit = request.args.get("limit", default=500, type=int)
        presses, total = store.get_presses(max(1, min(limit, 10000)))
        settings = store.get_settings()
        return jsonify(presses=presses, total=total, button=button_state(), gpio=button is not None,
                       debounce_ms=settings["button_debounce_ms"],
                       min_press_ms=settings["button_min_press_ms"])

    @app.get("/api/button/presses.csv")
    def presses_csv():
        import csv
        import io
        presses, _ = store.get_presses()
        out = io.StringIO()
        fields = ["at", "duration_ms", "counted", "result", "glitches_before", "source", "stuck"]
        writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(presses)
        return app.response_class(out.getvalue(), mimetype="text/csv", headers={
            "Content-Disposition": "attachment; filename=lightbox-button-presses.csv"})

    @app.delete("/api/button/presses")
    def clear_presses():
        store.clear_presses()
        return "", 204

    @app.post("/api/lights")
    def lights():
        data = body()
        on = data.get("on")
        if not isinstance(on, bool):
            raise Invalid("'on' must be true or false")
        channel = data.get("channel")
        # All on/off decides every light itself; a single-channel toggle starts from the
        # after-show state.
        player.stop(end_state=channel is not None, by="relay_test")
        if channel is None:
            relays.set_all(on)
        elif isinstance(channel, int) and 1 <= channel <= CHANNEL_COUNT:
            relays.set(channel, on)
        else:
            raise Invalid("channel must be 1-%d" % CHANNEL_COUNT)
        return jsonify(player.status())

    # ---------- UI ----------
    @app.get("/")
    @app.get("/<path:path>")
    def ui(path="index.html"):
        if path.startswith("api/"):
            abort(404)
        if not os.path.isdir(STATIC_DIR):
            return ("Web UI not built. Run `npm run build` in web/ (deploy.ps1 does this).", 503)
        full = os.path.join(STATIC_DIR, path)
        if not os.path.isfile(full):
            path = "index.html"
        resp = send_from_directory(STATIC_DIR, path)
        if path == "index.html":
            resp.cache_control.no_cache = True
        return resp

    return app
