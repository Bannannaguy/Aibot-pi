"""HTTP server: serves the web interface and exposes the Knox API routes.

This file only knows about web requests and responses. All chat, memory, mood,
and Ollama work is done by `backend`, so new interfaces (voice, camera, etc.)
can reuse the same backend without going through HTTP.
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import backend, config

STATIC_DIR = config.STATIC_DIR

# Think of each GET/POST URL as a menu item:
#   GET  /               -> the web page
#   GET  /api/state      -> model names, prompt, history, mood
#   GET  /api/mood       -> current mood
#   GET  /api/memories   -> saved memories + category list
#   POST /api/chat       -> stream a chat reply (newline-separated JSON)
#   POST /api/mood       -> set mood or adjust it by a delta
#   POST /api/reset      -> clear conversation history
#   POST /api/prompt     -> save a new system prompt
#   POST /api/memories   -> add a memory
#   POST /api/memories/delete -> remove a memory
#   POST /api/voice/listen    -> record mic + transcribe with Whisper
#   POST /api/voice/speak     -> speak text aloud with Piper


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

    def read_json(self):
        """Read the JSON request body, or return None if it is invalid."""
        # Content-Length is the number of bytes the browser sent.
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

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
        else:
            self.send_json({"error": "Not found"}, 404)

    # ---- POST routes -----------------------------------------------------
    def do_POST(self):
        route = urlparse(self.path).path
        data = self.read_json()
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
        elif route == "/api/voice/listen":
            self.handle_listen(data)
        elif route == "/api/voice/speak":
            self.handle_speak(data)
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
        """Record from the microphone and return the Whisper transcription."""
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

    def handle_speak(self, data):
        """Speak text through the robot speakers using Piper."""
        text = str(data.get("text", "")).strip()
        if not text:
            self.send_json({"error": "Text cannot be empty"}, 400)
            return

        import server

        try:
            server.Piper_speak(text)
        except Exception as exc:
            self.send_json({"error": f"Voice output failed: {exc}"}, 503)
            return
        self.send_json({"ok": True})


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
