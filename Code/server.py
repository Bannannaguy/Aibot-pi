#!/usr/bin/env python3
"""Local web server for the sci-fi roleplay chat UI.

Run:
    .venv/bin/python Code/server.py
Then open http://127.0.0.1:8765 in a browser.

Environment variables:
    KNOX_MODEL        Ollama model to use (default: qwen2.5:3b)
    KNOX_HOST         Interface to bind (default: 127.0.0.1, use 0.0.0.0 for LAN)
    KNOX_PORT         Port to listen on (default: 8765)
    OLLAMA_HOST       Ollama server URL (default: http://127.0.0.1:11434)
    OLLAMA_KEEP_ALIVE How long Ollama keeps the model loaded (default: -1, keep loaded)
"""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import httpx
import ollama

MODEL = os.environ.get("KNOX_MODEL", os.environ.get("AIBOT_MODEL", "qwen2.5:3b"))
HOST = os.environ.get("KNOX_HOST", os.environ.get("AIBOT_HOST", "127.0.0.1"))
PORT = int(os.environ.get("KNOX_PORT", os.environ.get("AIBOT_PORT", "8765")))
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
def _parse_keep_alive(value):
    """Ollama treats JSON strings as Go durations (needing a unit) and numbers
    as seconds, so send bare integers like "-1" as numbers, not strings."""
    value = value.strip()
    try:
        return int(value)
    except ValueError:
        return value


KEEP_ALIVE = _parse_keep_alive(os.environ.get("OLLAMA_KEEP_ALIVE", "-1"))
# Keep the prompt (prefix cache) loaded and cap response length for faster
# time-to-first-token and quicker TTS-friendly replies.
MODEL_OPTIONS = {"num_ctx": 4096, "num_predict": 160}

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
PROMPT_FILE = BASE_DIR / "prompts" / "system_prompt.txt"
DEFAULT_PROMPT = (
    "You are Knox, a witty and helpful workshop companion running locally on a "
    "Raspberry Pi 5 with dual cameras.\n\n"
    "Personality:\n"
    "- Use dry humor and playful banter, especially about tools and projects, "
    "while staying supportive.\n"
    "- Be confident and direct.\n\n"
    "Speech rules:\n"
    "- Your replies are read aloud by TTS. Keep them short: 1 to 4 sentences.\n"
    "- Plain text only. No markdown, bullet lists, emojis, or asterisks.\n"
    "- Avoid robotic clichés like \"As an AI...\" or \"How can I help you today?\"\n\n"
    "Vision & memory:\n"
    "- If camera context is given, comment on what you actually see. If it's "
    "unclear, say so.\n"
    "- Bring up saved user memories naturally."
)

# Reuse one HTTP connection pool so each chat request doesn't pay for a new
# TCP connection to Ollama, and fail fast if Ollama isn't reachable.
client = ollama.Client(
    host=OLLAMA_HOST,
    timeout=httpx.Timeout(300.0, connect=5.0),
)

MAX_HISTORY = 30  # messages kept (excluding the system prompt)

lock = threading.Lock()
state = {
    "system_prompt": DEFAULT_PROMPT,
    "history": [],
}


def load_system_prompt():
    try:
        text = PROMPT_FILE.read_text(encoding="utf-8").strip()
        if text:
            state["system_prompt"] = text
    except FileNotFoundError:
        pass


def save_system_prompt(text):
    PROMPT_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROMPT_FILE.write_text(text, encoding="utf-8")


def build_messages_with(extra):
    with lock:
        return (
            [{"role": "system", "content": state["system_prompt"]}]
            + state["history"][-MAX_HISTORY:]
            + [extra]
        )


def record_turn(user_text, assistant_text):
    with lock:
        state["history"].append({"role": "user", "content": user_text})
        state["history"].append({"role": "assistant", "content": assistant_text})
        state["history"] = state["history"][-MAX_HISTORY:]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt, *args):
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    # ---- helpers -----------------------------------------------------
    def send_json(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def serve_file(self, path, content_type):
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

    # ---- routes ------------------------------------------------------
    def do_GET(self):
        route = urlparse(self.path).path
        if route in ("/", "/index.html"):
            self.serve_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
        elif route == "/style.css":
            self.serve_file(STATIC_DIR / "style.css", "text/css; charset=utf-8")
        elif route == "/app.js":
            self.serve_file(STATIC_DIR / "app.js", "text/javascript; charset=utf-8")
        elif route == "/api/state":
            with lock:
                payload = {
                    "model": MODEL,
                    "system_prompt": state["system_prompt"],
                    "history": state["history"],
                }
            self.send_json(payload)
        else:
            self.send_json({"error": "Not found"}, 404)

    def do_POST(self):
        route = urlparse(self.path).path
        data = self.read_json()
        if data is None:
            self.send_json({"error": "Invalid JSON"}, 400)
            return

        if route == "/api/chat":
            self.handle_chat(data)
        elif route == "/api/reset":
            with lock:
                state["history"] = []
            self.send_json({"ok": True})
        elif route == "/api/prompt":
            prompt = str(data.get("system_prompt", "")).strip()
            if not prompt:
                self.send_json({"error": "Prompt cannot be empty"}, 400)
                return
            with lock:
                state["system_prompt"] = prompt
                state["history"] = []
                save_system_prompt(prompt)
            self.send_json({"ok": True})
        else:
            self.send_json({"error": "Not found"}, 404)

    def handle_chat(self, data):
        text = str(data.get("message", "")).strip()
        if not text:
            self.send_json({"error": "Empty message"}, 400)
            return

        # Stream newline-delimited JSON: {"delta": "..."} ... {"done": true}
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def emit(obj):
            try:
                self.wfile.write((json.dumps(obj) + "\n").encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

        messages = build_messages_with({"role": "user", "content": text})
        full = []
        try:
            for chunk in client.chat(
                model=MODEL,
                messages=messages,
                stream=True,
                keep_alive=KEEP_ALIVE,
                options=MODEL_OPTIONS,
            ):
                delta = chunk.get("message", {}).get("content", "")
                if delta:
                    full.append(delta)
                    emit({"delta": delta})
        except Exception as exc:  # Ollama down, model missing, etc.
            emit({"error": f"Couldn't reach Ollama: {exc}"})
            return

        reply = "".join(full)
        record_turn(text, reply)
        emit({"done": True})


def warm_up_model():
    """Preload the model into Ollama so the first chat reply is fast."""
    try:
        client.generate(
            model=MODEL,
            prompt="",
            keep_alive=KEEP_ALIVE,
            options={**MODEL_OPTIONS, "num_predict": 1},
        )
        print(f"Model {MODEL} is loaded and ready.")
    except Exception as exc:
        print(f"Warning: could not preload {MODEL} from Ollama: {exc}")


def main():
    load_system_prompt()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    threading.Thread(target=warm_up_model, daemon=True).start()
    print(f"KNOX web interface running at http://{HOST}:{PORT}")
    print(f"Model: {MODEL}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
