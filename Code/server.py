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

import datetime
import json
import os
import re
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
MEMORY_FILE = BASE_DIR / "memories.json"
MAX_MEMORIES = 200
MAX_INJECTED_MEMORIES = 6
MEMORY_MAX_CHARS = 300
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
    "- Saved memories about the user may appear in brackets before a message. "
    "Use them naturally when relevant, and never list them out.\n"
    "- When the user shares a lasting fact worth keeping (name, preferences, "
    "projects, tools), end your reply with [REMEMBER: short fact in third "
    "person]. It is saved and hidden from the chat."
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
    "memories": [],
}


def _now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _write_memories(memories):
    try:
        MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = MEMORY_FILE.with_name(MEMORY_FILE.name + ".tmp")
        tmp.write_text(
            json.dumps({"memories": memories}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, MEMORY_FILE)
    except OSError as exc:
        print(f"Warning: could not save memories: {exc}")


def load_memories():
    memories = []
    try:
        raw = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        items = raw.get("memories", []) if isinstance(raw, dict) else raw
        if isinstance(items, list):
            for item in items:
                if isinstance(item, str):
                    text, created = item, None
                elif isinstance(item, dict):
                    text = str(item.get("text", ""))
                    created = item.get("created")
                else:
                    continue
                text = " ".join(text.split()).strip()[:MEMORY_MAX_CHARS]
                if text:
                    memories.append(
                        {"text": text, "created": str(created) if created else _now_iso()}
                    )
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        print(f"Warning: could not read memories from {MEMORY_FILE}")
    with lock:
        state["memories"] = memories[-MAX_MEMORIES:]
    return len(state["memories"])


def list_memories():
    with lock:
        return [dict(m) for m in state["memories"]]


def add_memory(text):
    text = " ".join(str(text).split()).strip().strip("\"'").strip()
    if not text:
        return False
    text = text[:MEMORY_MAX_CHARS].rstrip()
    key = text.casefold()
    with lock:
        if any(m["text"].casefold() == key for m in state["memories"]):
            return False
        state["memories"].append({"text": text, "created": _now_iso()})
        state["memories"] = state["memories"][-MAX_MEMORIES:]
        _write_memories(state["memories"])
    print(f"Memory saved: {text}")
    return True


def delete_memory(text):
    key = " ".join(str(text).split()).strip().casefold()
    if not key:
        return False
    with lock:
        before = len(state["memories"])
        state["memories"] = [
            m for m in state["memories"] if m["text"].casefold() != key
        ]
        changed = len(state["memories"]) != before
        if changed:
            _write_memories(state["memories"])
    return changed


_WORD_RE = re.compile(r"[a-z0-9']+")
_STOPWORDS = frozenset(
    """
    a about after again all also am an and any are as at be because been before
    being but by can could did do does doing don't dont for from get got had has
    have having he her here hers him his how i if in into is it its just know
    like me more most my no nor not now of off on once only or other our out over
    own please really remember same she should so some such tell than that the
    their them then there these they this those through to too under until up
    very was we were what when where which while who whom why will with would yes
    you your yours
    """.split()
)


def _keywords(text):
    words = set()
    for raw in _WORD_RE.findall(str(text).lower()):
        word = raw.replace("'s", "").strip("'")
        if len(word) < 3 or word in _STOPWORDS:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        words.add(word)
    return words


def relevant_memories(query_text, limit=MAX_INJECTED_MEMORIES):
    query_words = _keywords(query_text)
    if not query_words:
        return []
    with lock:
        memories = list(state["memories"])
    scored = []
    for memory in memories:
        overlap = query_words & _keywords(memory["text"])
        if overlap:
            scored.append((len(overlap), memory["created"], memory["text"]))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [text for _, _, text in scored[:limit]]


_REMEMBER_RE = re.compile(
    r"\b(?:please\s+)?(?:remember(?:\s+that)?|(?:don'?t|do\s+not)\s+forget(?:\s+that)?)"
    r"\b[:,]?\s+(.+)",
    re.IGNORECASE,
)
_REMEMBER_GUARD_WORDS = frozenset(
    {
        "i", "you", "we", "they", "he", "she", "it", "to", "not", "can", "could",
        "would", "will", "did", "do", "does", "ever", "still", "already", "just",
        "who", "that", "which",
    }
)


def extract_remember_fact(text):
    """Return a fact from an explicit 'remember ...' instruction, if any."""
    if text.rstrip().endswith("?"):
        return None
    match = _REMEMBER_RE.search(text)
    if not match:
        return None
    before = text[: match.start()].strip().lower()
    if before:
        last_word = before.split()[-1].strip(",!:;.")
        if last_word in _REMEMBER_GUARD_WORDS:
            return None
    fact = match.group(1).strip().strip("\"'").strip()
    return fact or None


REMEMBER_TAG_RE = re.compile(r"\[REMEMBER:\s*(.*?)\]", re.IGNORECASE | re.DOTALL)
_REMEMBER_TAG_PREFIX = "[REMEMBER:"


def filter_reply_chunk(buffer, delta="", flush=False):
    """Strip [REMEMBER: ...] tags from streamed text and save their facts.

    Returns (pending_buffer, safe_text_to_emit).
    """
    buffer += delta
    while True:
        match = REMEMBER_TAG_RE.search(buffer)
        if not match:
            break
        fact = match.group(1).strip()
        if fact:
            add_memory(fact)
        buffer = buffer[: match.start()] + buffer[match.end() :]

    if flush:
        idx = buffer.upper().rfind(_REMEMBER_TAG_PREFIX)
        if idx != -1 and "]" not in buffer[idx:]:
            buffer = buffer[:idx]
        return "", buffer

    idx = buffer.rfind("[")
    if idx != -1:
        tail = buffer[idx:].upper()
        if tail.startswith(_REMEMBER_TAG_PREFIX) or _REMEMBER_TAG_PREFIX.startswith(tail):
            return buffer[idx:], buffer[:idx]
    return "", buffer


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


def compose_user_message(text):
    """Attach relevant saved memories to the outgoing user message.

    Injected into the final message (not the system prefix) so the cached
    system prompt + history stays reusable by Ollama between turns.
    """
    with lock:
        recent = [
            m["content"] for m in state["history"][-6:] if m["role"] == "user"
        ]
    memories = relevant_memories("\n".join(recent + [text]))
    if not memories:
        return text
    lines = "\n".join(f"- {m}" for m in memories)
    return (
        "[Saved memories about the user (use naturally when relevant):\n"
        f"{lines}]\n\n{text}"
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
        elif route == "/api/memories":
            self.send_json({"memories": list_memories()})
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
        elif route == "/api/memories":
            text = str(data.get("text", "")).strip()
            if not text:
                self.send_json({"error": "Memory cannot be empty"}, 400)
                return
            added = add_memory(text)
            self.send_json(
                {"ok": True, "added": added, "memories": list_memories()}
            )
        elif route == "/api/memories/delete":
            text = str(data.get("text", "")).strip()
            removed = delete_memory(text) if text else False
            self.send_json(
                {"ok": True, "removed": removed, "memories": list_memories()}
            )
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

        fact = extract_remember_fact(text)
        if fact:
            add_memory(fact)

        messages = build_messages_with(
            {"role": "user", "content": compose_user_message(text)}
        )
        full = []
        pending = ""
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
                    pending, safe = filter_reply_chunk(pending, delta)
                    if safe:
                        full.append(safe)
                        emit({"delta": safe})
            pending, safe = filter_reply_chunk(pending, "", flush=True)
            if safe:
                full.append(safe)
                emit({"delta": safe})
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
    memory_count = load_memories()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    threading.Thread(target=warm_up_model, daemon=True).start()
    print(f"KNOX web interface running at http://{HOST}:{PORT}")
    print(f"Model: {MODEL}  ({memory_count} memories loaded, Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
