"""HTTP server: serves the web interface and exposes the Knox API routes.

This file only knows about web requests and responses. All chat, memory, mood,
voice, camera, and blurt work is done by the modules in `knox/`, so new
interfaces can reuse the same backend without going through HTTP.
"""

import json
import os
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import backend, config, stt

STATIC_DIR = config.STATIC_DIR

# Think of each GET/POST URL as a menu item:
#   GET  /                       -> the web page
#   GET  /api/state              -> model names, prompt, history, mood
#   GET  /api/mood               -> current mood and pending background count
#   GET  /api/memories           -> saved memories + category list
#   GET  /api/blurts             -> queued spontaneous blurts + enabled state
#   GET  /api/camera/snapshot    -> one RAM-only base64 camera frame
#   POST /api/chat               -> stream a chat reply (newline-separated JSON)
#   POST /api/mood               -> set mood or adjust it by a delta
#   POST /api/reset              -> clear conversation history
#   POST /api/prompt             -> save a new system prompt
#   POST /api/memories           -> add a memory
#   POST /api/memories/delete    -> remove a memory
#   POST /api/blurt              -> toggle blurts / trigger an immediate blurt
#   POST /api/camera/snapshot    -> same as GET snapshot
#   POST /api/camera/save        -> explicitly save a capture (with cleanup)
#   POST /api/voice/listen       -> legacy server-side mic record + transcribe
#   POST /api/voice/transcribe   -> transcribe uploaded browser audio
#   POST /api/voice/recording    -> tell the server the browser mic is active
#   POST /api/voice/speak        -> speak text aloud with Piper
#   POST /api/voice/stop         -> barge-in: interrupt current/queued speech

_AUDIO_SUFFIXES = {
    "audio/webm": ".webm",
    "video/webm": ".webm",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/ogg": ".ogg",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/m4a": ".m4a",
    "audio/flac": ".flac",
}


def _parse_multipart_audio(raw_body, content_type):
    """Extract the first file/audio part from a multipart/form-data body."""
    boundary = None
    for part in str(content_type).split(";"):
        part = part.strip()
        if part.lower().startswith("boundary="):
            boundary = part.split("=", 1)[1].strip().strip('"')
            break
    if not boundary:
        return b""
    delimiter = b"--" + boundary.encode("ascii", "ignore")
    for part in raw_body.split(delimiter):
        if b"\r\n\r\n" not in part:
            continue
        headers, body = part.split(b"\r\n\r\n", 1)
        if body.endswith(b"\r\n"):
            body = body[:-2]
        if (
            b"filename=" in headers
            or b'name="audio"' in headers
            or b'name="file"' in headers
        ):
            return body
    return b""


class Handler(BaseHTTPRequestHandler):
    # HTTP/1.0 closes the connection after each request. That is simple and
    # works well with streaming responses from /api/chat.
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):
        # Override the default logger so requests show up in our server log.
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    # ---- response helpers ------------------------------------------------
    def send_json(self, payload, status=200):
        """Send a Python dict/list as a JSON HTTP response."""
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        # Headers tell the browser what kind of data follows and its size.
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_body_bytes(self):
        """Read the raw request body bytes."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            return b""
        return self.rfile.read(length)

    def read_json(self, raw=None):
        """Parse JSON body bytes, or return None if invalid/empty invalid."""
        if raw is None:
            raw = self.read_body_bytes()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def serve_file(self, path, content_type):
        """Send a file from Code/static/ with the given Content-Type."""
        try:
            body = path.read_bytes()
        except OSError:
            self.send_json({"error": "Not found"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # ---- GET routes ------------------------------------------------------
    def do_GET(self):
        # urlparse splits "/api/state?x=1" into path "/api/state" and query.
        route = urlparse(self.path).path
        if route in ("/", "/index.html"):
            self.serve_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
        elif route == "/style.css":
            self.serve_file(STATIC_DIR / "style.css", "text/css; charset=utf-8")
        elif route == "/app.js":
            self.serve_file(STATIC_DIR / "app.js", "text/javascript; charset=utf-8")
        elif route == "/api/state":
            self.send_json(backend.get_state_payload())
        elif route == "/api/mood":
            self.send_json(backend.get_mood_payload())
        elif route == "/api/memories":
            self.send_json(backend.get_memories_payload())
        elif route == "/api/blurts":
            import server

            self.send_json(server.Blurt_poll())
        elif route == "/api/camera/snapshot":
            self.handle_camera_snapshot()
        else:
            self.send_json({"error": "Not found"}, 404)

    # ---- POST routes -----------------------------------------------------
    def do_POST(self):
        route = urlparse(self.path).path
        raw = self.read_body_bytes()

        # Browser microphone uploads can be multipart form data or raw audio,
        # so they bypass JSON parsing.
        if route == "/api/voice/transcribe":
            self.handle_transcribe(raw)
            return

        data = self.read_json(raw)
        if data is None:
            self.send_json({"error": "Invalid JSON"}, 400)
            return

        if route == "/api/chat":
            # Streaming gets its own handler because it writes many responses.
            self.handle_chat(data)
        elif route == "/api/mood":
            # Accept either {"mood": 3} to set it or {"delta": 1} to nudge it.
            if "mood" in data:
                backend.set_mood(data.get("mood"))
            elif "delta" in data:
                backend.adjust_mood(data.get("delta"))
            else:
                self.send_json({"error": "Expected mood or delta"}, 400)
                return
            self.send_json({"ok": True, **backend.get_mood_payload()})
        elif route == "/api/reset":
            # New conversation, same prompt, memories, and mood.
            backend.reset_history()
            self.send_json({"ok": True})
        elif route == "/api/prompt":
            prompt = str(data.get("system_prompt", "")).strip()
            if not prompt:
                self.send_json({"error": "Prompt cannot be empty"}, 400)
                return
            backend.apply_system_prompt(prompt)
            self.send_json({"ok": True})
        elif route == "/api/memories":
            text = str(data.get("text", "")).strip()
            if not text:
                self.send_json({"error": "Memory cannot be empty"}, 400)
                return
            self.send_json(backend.add_memory(text, data.get("category")))
        elif route == "/api/memories/delete":
            text = str(data.get("text", "")).strip()
            self.send_json(backend.delete_memory(text))
        elif route == "/api/blurt":
            self.handle_blurt(data)
        elif route == "/api/camera/snapshot":
            self.handle_camera_snapshot()
        elif route == "/api/camera/save":
            self.handle_camera_save(data)
        elif route == "/api/voice/listen":
            self.handle_listen(data)
        elif route == "/api/voice/recording":
            stt.set_recording(bool(data.get("recording")))
            self.send_json({"ok": True, "recording": stt.is_recording()})
        elif route == "/api/voice/speak":
            self.handle_speak(data)
        elif route == "/api/voice/stop":
            self.handle_voice_stop()
        else:
            self.send_json({"error": "Not found"}, 404)

    def handle_chat(self, data):
        text = str(data.get("message", "")).strip()
        if not text:
            self.send_json({"error": "Empty message"}, 400)
            return

        # Normal JSON is one big response. Chat streams instead, using NDJSON
        # (newline-delimited JSON): one small JSON object per line, for example
        #   {"delta": "Hello"}
        #   {"delta": " there!"}
        #   {"done": true}
        # The browser reads each line as it arrives so text appears live.
        # There is no Content-Length because we do not know the total size yet.
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def emit(obj):
            try:
                self.wfile.write((json.dumps(obj) + "\n").encode("utf-8"))
                # flush() pushes the bytes out right away instead of buffering.
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                # The browser closed the tab or cancelled; ignore it quietly.
                pass

        # Imported here (not at the top) because server.py imports this file.
        # The main chat loop uses the simple Arduino-style Ollama_stream()
        # function from server.py, which handles mood, memory, and history.
        import server

        try:
            for piece in server.Ollama_stream(text):
                emit({"delta": piece})
        except Exception as exc:
            emit({"error": str(exc)})
            return
        emit({"done": True})

    def handle_listen(self, data):
        """Legacy endpoint: record with arecord and return transcription."""
        try:
            seconds = int(data.get("seconds", 5))
        except (TypeError, ValueError):
            seconds = 5
        seconds = max(1, min(30, seconds))

        import server

        server._Mic_mark_pressed()
        try:
            text = server.Whisper_listen(seconds=seconds)
        except Exception as exc:
            self.send_json({"error": f"Voice input failed: {exc}"}, 503)
            return
        self.send_json({"ok": True, "text": text})

    def handle_transcribe(self, raw_body):
        """Transcribe browser-recorded audio sent as JSON, multipart, or raw."""
        content_type = self.headers.get("Content-Type", "") or ""
        mime = content_type.split(";", 1)[0].strip().lower()
        suffix = ".webm"
        audio_bytes = b""
        try:
            if mime == "multipart/form-data":
                audio_bytes = _parse_multipart_audio(raw_body, content_type)
            elif mime == "application/json":
                data = self.read_json(raw_body)
                if data is None:
                    self.send_json({"error": "Invalid JSON"}, 400)
                    return
                audio = (
                    data.get("audio")
                    or data.get("audio_base64")
                    or data.get("data")
                    or ""
                )
                if isinstance(audio, str) and audio.startswith("data:"):
                    header, _, payload = audio.partition(",")
                    if ";" in header:
                        mime = header[5:].split(";", 1)[0].lower()
                    audio = payload
                if isinstance(audio, str):
                    import base64

                    audio_bytes = base64.b64decode(audio)
                elif isinstance(audio, (bytes, bytearray)):
                    audio_bytes = bytes(audio)
                mime = str(data.get("mime") or data.get("type") or mime).split(";")[0]
            else:
                audio_bytes = raw_body
                if not mime.startswith("audio/") and not mime.startswith("video/"):
                    mime = "audio/webm"
            suffix = _AUDIO_SUFFIXES.get(mime, suffix)
            if not audio_bytes:
                self.send_json({"error": "No audio received"}, 400)
                return

            import server

            stt.set_recording(False)
            temp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
            temp_path = temp.name
            try:
                temp.write(audio_bytes)
                temp.close()
                text = server.Whisper_transcribe(temp_path)
            finally:
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
        except Exception as exc:
            self.send_json({"error": f"Transcription failed: {exc}"}, 503)
            return
        self.send_json({"ok": True, "text": text or ""})

    def handle_speak(self, data):
        """Speak text through the robot speakers using Piper."""
        text = str(data.get("text", "")).strip()
        if not text:
            self.send_json({"error": "Text cannot be empty"}, 400)
            return

        # Never talk over an active microphone.
        if stt.is_recording():
            self.send_json({"ok": True, "skipped": True, "reason": "recording"})
            return

        import server

        try:
            server.Piper_speak(text)
        except Exception as exc:
            self.send_json({"error": f"Voice output failed: {exc}"}, 503)
            return
        self.send_json({"ok": True})

    def handle_voice_stop(self):
        """Barge-in: interrupt current playback and cancel queued speech."""
        import server

        try:
            stopped = server.Piper_stop()
        except Exception as exc:
            self.send_json({"error": f"Voice stop failed: {exc}"}, 503)
            return
        self.send_json({"ok": True, "stopped": bool(stopped)})

    def handle_blurt(self, data):
        """Toggle blurts or trigger an immediate blurt."""
        import server

        action = str(data.get("action", "")).strip().lower()
        try:
            if "enabled" in data:
                server.Blurt_set_enabled(bool(data.get("enabled")))
            elif action in {"on", "enable"}:
                server.Blurt_set_enabled(True)
            elif action in {"off", "disable"}:
                server.Blurt_set_enabled(False)
            elif action == "trigger" or data.get("trigger"):
                server.Blurt_trigger()
            elif action == "toggle" or data.get("toggle"):
                server.Blurt_toggle()
            elif action in {"", "status", "state"}:
                pass
            else:
                self.send_json({"error": f"Unknown blurt action: {action}"}, 400)
                return
        except Exception as exc:
            self.send_json({"error": f"Blurt action failed: {exc}"}, 503)
            return
        self.send_json({"ok": True, **server.Blurt_state()})

    def handle_camera_snapshot(self):
        """Return one RAM-only base64 camera frame (never writes disk)."""
        import server

        try:
            self.send_json(server.Camera_snapshot())
        except Exception as exc:
            self.send_json({"error": f"Camera capture failed: {exc}"}, 503)

    def handle_camera_save(self, data):
        """Explicitly save a camera capture to disk and clean old files."""
        import server

        try:
            image = data.get("image") if isinstance(data, dict) else None
            result = server.Camera_save(image if image else None)
        except Exception as exc:
            self.send_json({"error": f"Camera save failed: {exc}"}, 503)
            return
        self.send_json(result)


def create_server():
    """Create the threaded HTTP server without starting its loop.

    ThreadingHTTPServer handles each request in its own thread, so the page can
    keep polling mood/memories while a chat reply is still streaming.
    """
    return ThreadingHTTPServer((config.HOST, config.PORT), Handler)


def run_server():
    """Serve the Knox interface until interrupted."""
    server = create_server()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()
