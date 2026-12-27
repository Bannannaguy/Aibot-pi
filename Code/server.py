#!/usr/bin/env python3
"""Local web server for the sci-fi roleplay chat UI.

Run:
    .venv/bin/python Code/server.py
Then open http://127.0.0.1:8765 in a browser.

Environment variables:
    KNOX_MODEL          Ollama model to use (default: qwen2.5:3b)
    KNOX_DECISION_MODEL Ollama model for memory decisions (default: same as KNOX_MODEL)
    KNOX_HOST           Interface to bind (default: 127.0.0.1, use 0.0.0.0 for LAN)
    KNOX_PORT           Port to listen on (default: 8765)
    OLLAMA_HOST         Ollama server URL (default: http://127.0.0.1:11434)
    OLLAMA_KEEP_ALIVE   How long Ollama keeps the model loaded (default: -1, keep loaded)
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
DECISION_MODEL = os.environ.get("KNOX_DECISION_MODEL", MODEL)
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
MOOD_FILE = BASE_DIR / "mood.json"
MOOD_MIN = -5
MOOD_MAX = 5
DEFAULT_MOOD = 0
MAX_MEMORIES = 200
MAX_INJECTED_MEMORIES = 6
MEMORY_MAX_CHARS = 300
MEMORY_CATEGORIES = ("short_term", "personal", "preferences", "routine", "general")
DEFAULT_MEMORY_CATEGORY = "general"
MEMORY_CATEGORY_LABELS = {
    "short_term": "short-term",
    "personal": "personal",
    "preferences": "preferences",
    "routine": "routine",
    "general": "general",
}
_CATEGORY_ALIASES = {
    "short_term": "short_term",
    "shortterm": "short_term",
    "short": "short_term",
    "temporary": "short_term",
    "temp": "short_term",
    "personal": "personal",
    "profile": "personal",
    "identity": "personal",
    "preferences": "preferences",
    "preference": "preferences",
    "prefs": "preferences",
    "pref": "preferences",
    "likes": "preferences",
    "routine": "routine",
    "routines": "routine",
    "habits": "routine",
    "habit": "routine",
    "schedule": "routine",
    "general": "general",
    "other": "general",
    "misc": "general",
    "miscellaneous": "general",
}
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
    "- A background decision model automatically saves lasting facts from the "
    "conversation in five categories: short-term, personal, preferences, "
    "routine, and general. Never mention saving memories.\n\n"
    "Mood:\n"
    "- You have a mood from -5 (mad or furious at the user) to +5 (very happy).\n"
    "- Your current mood is included in brackets with each message. Let it "
    "subtly shape your tone: lower moods are colder, shorter, and more "
    "irritated or sarcastic; higher moods are warmer, more playful, and "
    "enthusiastic. Stay in character and never announce the numeric mood."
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
    "mood": DEFAULT_MOOD,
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


def clamp_mood(value):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return DEFAULT_MOOD
    return max(MOOD_MIN, min(MOOD_MAX, number))


def mood_label(value):
    value = clamp_mood(value)
    if value <= -4:
        return "furious"
    if value <= -2:
        return "angry"
    if value == -1:
        return "annoyed"
    if value == 0:
        return "neutral"
    if value <= 2:
        return "pleased"
    if value <= 4:
        return "happy"
    return "delighted"


def _write_mood(value):
    try:
        MOOD_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = MOOD_FILE.with_name(MOOD_FILE.name + ".tmp")
        tmp.write_text(
            json.dumps({"mood": value, "updated": _now_iso()}, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, MOOD_FILE)
    except OSError as exc:
        print(f"Warning: could not save mood: {exc}")


def load_mood():
    value = DEFAULT_MOOD
    try:
        raw = json.loads(MOOD_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("mood", DEFAULT_MOOD)
        value = clamp_mood(raw)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        print(f"Warning: could not read mood from {MOOD_FILE}")
    with lock:
        state["mood"] = value
    return value


def get_mood():
    with lock:
        return state["mood"]


def mood_payload():
    value = get_mood()
    return {
        "mood": value,
        "label": mood_label(value),
        "min": MOOD_MIN,
        "max": MOOD_MAX,
    }


def set_mood(value):
    value = clamp_mood(value)
    with lock:
        state["mood"] = value
        _write_mood(value)
    print(f"Mood set: {value:+d} ({mood_label(value)})")
    return value


def adjust_mood(delta):
    try:
        delta = int(round(float(delta)))
    except (TypeError, ValueError):
        delta = 0
    delta = max(-2, min(2, delta))
    if not delta:
        return get_mood()
    with lock:
        old = state["mood"]
        value = clamp_mood(old + delta)
        state["mood"] = value
        if value != old:
            _write_mood(value)
    if value != old:
        print(f"Mood changed: {old:+d} -> {value:+d} ({mood_label(value)})")
    return value


def normalize_category(value):
    if value is None:
        return None
    key = re.sub(r"[\s\-]+", "_", str(value).strip().strip("\"'").casefold())
    return _CATEGORY_ALIASES.get(key)


_ONE_TIME_RE = re.compile(
    r"\b(today|tonight|tomorrow|right now|currently|this week|this weekend|now)\b",
    re.IGNORECASE,
)
_RECURRING_RE = re.compile(
    r"\b(every|each day|daily|weekly|monthly|usually|always|routine|schedule|habit)\b",
    re.IGNORECASE,
)


def refine_memory_category(text, category):
    """Keep one-time 'today' tasks out of the routine category."""
    if (
        category == "routine"
        and _ONE_TIME_RE.search(str(text))
        and not _RECURRING_RE.search(str(text))
    ):
        return "short_term"
    return category


def guess_memory_category(text):
    """Keyword fallback used when the decision model cannot be reached."""
    lower = str(text).casefold()
    if re.search(
        r"\b(today|tonight|tomorrow|right now|currently|this week|this weekend|"
        r"remind|reminder|todo|to-do|working on|need to|plan to|planning to|"
        r"going to|about to)\b",
        lower,
    ):
        return "short_term"
    if re.search(
        r"\b(every|each day|daily|weekly|monthly|usually|routine|schedule|habit|"
        r"mornings?|evenings?|afternoons?|nights?|weekends?|mondays?|tuesdays?|"
        r"wednesdays?|thursdays?|fridays?|saturdays?|sundays?)\b",
        lower,
    ):
        return "routine"
    if re.search(
        r"\b(like[sd]?|love[sd]?|hate[sd]?|dislike[sd]?|enjoy[sd]?|favorite|"
        r"favourite|prefer(?:s|red|ence)?|rather|allergic)\b",
        lower,
    ):
        return "preferences"
    if re.search(
        r"\b(name is|named|called|live[sd]? in|born|birthday|wife|husband|"
        r"partner|girlfriend|boyfriend|son|daughter|kids?|child|children|dog|"
        r"cat|pets?|job|works? at|family|brother|sister|mom|dad|age|years old)\b",
        lower,
    ):
        return "personal"
    return DEFAULT_MEMORY_CATEGORY


def load_memories():
    memories = []
    try:
        raw = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        items = raw.get("memories", []) if isinstance(raw, dict) else raw
        if isinstance(items, list):
            for item in items:
                if isinstance(item, str):
                    text, created, category = item, None, None
                elif isinstance(item, dict):
                    text = str(item.get("text", ""))
                    created = item.get("created")
                    category = normalize_category(item.get("category"))
                else:
                    continue
                text = " ".join(text.split()).strip()[:MEMORY_MAX_CHARS]
                if text:
                    memories.append(
                        {
                            "text": text,
                            "category": category or guess_memory_category(text),
                            "created": str(created) if created else _now_iso(),
                        }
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


def add_memory(text, category=None):
    text = " ".join(str(text).split()).strip().strip("\"'").strip()
    if not text:
        return False
    text = text[:MEMORY_MAX_CHARS].rstrip()
    category = normalize_category(category) or guess_memory_category(text)
    key = text.casefold()
    with lock:
        if any(m["text"].casefold() == key for m in state["memories"]):
            return False
        state["memories"].append(
            {"text": text, "category": category, "created": _now_iso()}
        )
        state["memories"] = state["memories"][-MAX_MEMORIES:]
        _write_memories(state["memories"])
    print(f"Memory saved [{category}]: {text}")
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
            category = memory.get("category") or DEFAULT_MEMORY_CATEGORY
            scored.append((len(overlap), memory["created"], category, memory["text"]))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [
        {"text": text, "category": category}
        for _, _, category, text in scored[:limit]
    ]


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


DECISION_SYSTEM_PROMPT = (
    "You are Knox's memory decision model. Read the recent conversation and "
    "the latest user message. Decide whether the latest user message contains "
    "a fact worth saving in long-term memory.\n\n"
    "Categories (choose exactly one):\n"
    "- short_term: temporary context, current activity/project/task, "
    "immediate plans, reminders, anything happening today, tonight, or soon\n"
    "- personal: identity and personal details (name, age, location, family, "
    "pets, work, health, background)\n"
    "- preferences: likes, dislikes, favorites, preferred settings or styles\n"
    "- routine: recurring habits, schedules, or regular practices (daily, "
    "weekly, usually, every morning); not one-time activities\n"
    "- general: any other lasting fact that fits none of the above\n\n"
    "Rules:\n"
    "- Save facts stated by the user that help future conversations.\n"
    "- If the user describes what they are doing, working on, or need to do "
    "today/now/soon, save it as short_term.\n"
    "- Do not save questions, commands, social pleasantries, thanks, "
    "compliments, small talk, or passing moods.\n"
    "- Rewrite the memory as a concise third-person fact about the user, "
    "for example \"User's dog is named Max\", max 20 words.\n"
    "- If nothing is worth saving, set save to false.\n\n"
    "Mood:\n"
    "- Also rate how the latest user message affects Knox's mood on a scale "
    "from -5 (furious at the user) to +5 (very happy).\n"
    "- Return a small integer mood_delta from -2 to 2: -2 for insults, "
    "hostility, cruelty, or strong rudeness; -1 for mild rudeness or "
    "frustration; 0 for neutral, factual, or task-focused messages; +1 for "
    "friendly, polite, funny, or appreciative messages; +2 for praise, "
    "gratitude, affection, or great news about Knox.\n"
    "- Most messages should be 0 or +1. Do not overreact.\n"
    "- Reply with ONLY a JSON object in this shape: "
    "{\"save\": true, \"memory\": \"...\", \"category\": \"one of the five\", "
    "\"mood_delta\": 0}"
)

CATEGORY_SYSTEM_PROMPT = (
    "You classify one saved memory about the user into exactly one category.\n"
    "- short_term: temporary context, current activity/task, immediate plans, "
    "reminders, one-time things happening today or soon\n"
    "- personal: identity and personal details (name, age, location, family, "
    "pets, work, health, background)\n"
    "- preferences: likes, dislikes, favorites, preferred settings or styles\n"
    "- routine: recurring habits, schedules, or regular practices (every "
    "morning, usually, weekly); not one-time activities\n"
    "- general: any other lasting fact\n"
    "Rules: words like today, tonight, tomorrow, now, currently, this week, "
    "or a one-time activity mean short_term, never routine. Words like every, "
    "daily, weekly, usually, or always mean routine.\n"
    "Reply with ONLY JSON: {\"category\": \"one of the five category names\"}"
)

DECISION_OPTIONS = {"temperature": 0, "num_predict": 160, "num_ctx": 2048}


def _parse_json_object(content):
    if not content:
        return None
    text = str(content).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(text[start : end + 1])
            return data if isinstance(data, dict) else None
        except ValueError:
            pass
    return None


def _call_decision_model(system_prompt, user_prompt):
    try:
        response = client.chat(
            model=DECISION_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            format="json",
            keep_alive=KEEP_ALIVE,
            options=DECISION_OPTIONS,
        )
    except Exception as exc:
        print(f"Warning: memory decision model failed: {exc}")
        return None
    content = response.get("message", {}).get("content", "")
    data = _parse_json_object(content)
    if data is None:
        print(f"Warning: memory decision model returned invalid JSON: {content!r}")
    return data


def decide_memory(text, recent_messages=None):
    """Ask the decision model whether text contains a memory and classify it.

    Returns a dict with save/text/category, or None if the model failed.
    """
    context_lines = []
    for message in (recent_messages or [])[-4:]:
        content = " ".join(str(message.get("content", "")).split())[:300]
        if not content:
            continue
        speaker = "User" if message.get("role") == "user" else "Knox"
        context_lines.append(f"{speaker}: {content}")
    prompt = ""
    if context_lines:
        prompt += "Recent conversation:\n" + "\n".join(context_lines) + "\n\n"
    prompt += f"Latest user message:\n{str(text).strip()[:1000]}"

    data = _call_decision_model(DECISION_SYSTEM_PROMPT, prompt)
    if data is None:
        return None

    save_raw = data.get("save")
    if isinstance(save_raw, str):
        save = save_raw.strip().casefold() in {"true", "yes", "1", "save"}
    else:
        save = bool(save_raw)
    memory = str(data.get("memory") or data.get("text") or "").strip()
    category = normalize_category(data.get("category"))
    if save and not memory:
        save = False
    if save and not category:
        category = guess_memory_category(memory)
    if category:
        category = refine_memory_category(memory or text, category)
    return {
        "save": save,
        "text": memory,
        "category": category or DEFAULT_MEMORY_CATEGORY,
        "mood_delta": _parse_mood_delta(
            data.get("mood_delta", data.get("mood_change", 0))
        ),
    }


def _parse_mood_delta(value):
    try:
        delta = int(round(float(value)))
    except (TypeError, ValueError):
        return 0
    return max(-2, min(2, delta))


def classify_memory_category(text):
    """Use the decision model to pick a category for an explicit memory."""
    data = _call_decision_model(
        CATEGORY_SYSTEM_PROMPT,
        f"Memory: {str(text).strip()[:1000]}",
    )
    if data:
        category = normalize_category(
            data.get("category") or data.get("memory_category")
        )
        if category:
            return refine_memory_category(text, category)
    return guess_memory_category(text)


def process_turn_memories(user_text, recent_messages, tagged_facts=()):
    """Auto-classify memories and update mood from one completed chat turn."""
    try:
        explicit = extract_remember_fact(user_text)
        decision = decide_memory(user_text, recent_messages)
        if decision is not None:
            delta = decision.get("mood_delta", 0)
            if delta:
                adjust_mood(delta)
        if decision is None:
            if explicit:
                add_memory(explicit, guess_memory_category(explicit))
        elif decision["save"] and decision["text"]:
            add_memory(decision["text"], decision["category"])
        elif explicit:
            add_memory(explicit, classify_memory_category(explicit))

        for fact in tagged_facts:
            if (
                decision
                and decision["save"]
                and decision["text"].casefold() == fact.casefold()
            ):
                continue
            add_memory(fact, classify_memory_category(fact))
    except Exception as exc:
        print(f"Warning: memory processing failed: {exc}")


REMEMBER_TAG_RE = re.compile(r"\[REMEMBER:\s*(.*?)\]", re.IGNORECASE | re.DOTALL)
_REMEMBER_TAG_PREFIX = "[REMEMBER:"


def filter_reply_chunk(buffer, delta="", flush=False, on_fact=None):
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
            if on_fact is not None:
                on_fact(fact)
            else:
                add_memory(fact, guess_memory_category(fact))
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
    mood = get_mood()
    mood_line = f"[Knox's current mood: {mood:+d}/5 ({mood_label(mood)})]"
    prefix = ""
    if memories:
        lines = "\n".join(
            f"- [{MEMORY_CATEGORY_LABELS.get(m['category'], m['category'])}] "
            f"{m['text']}"
            for m in memories
        )
        prefix = (
            "[Saved memories about the user (use naturally when relevant):\n"
            f"{lines}]\n"
        )
    return f"{prefix}{mood_line}\n\n{text}"


def recent_history(limit=4):
    with lock:
        return [dict(m) for m in state["history"][-limit:]]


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
                    "decision_model": DECISION_MODEL,
                    "system_prompt": state["system_prompt"],
                    "history": state["history"],
                    "mood": state["mood"],
                    "mood_label": mood_label(state["mood"]),
                    "mood_min": MOOD_MIN,
                    "mood_max": MOOD_MAX,
                }
            self.send_json(payload)
        elif route == "/api/mood":
            self.send_json(mood_payload())
        elif route == "/api/memories":
            self.send_json(
                {
                    "memories": list_memories(),
                    "categories": [
                        {"key": key, "label": MEMORY_CATEGORY_LABELS[key]}
                        for key in MEMORY_CATEGORIES
                    ],
                }
            )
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
        elif route == "/api/mood":
            if "mood" in data:
                set_mood(data.get("mood"))
            elif "delta" in data:
                adjust_mood(data.get("delta"))
            else:
                self.send_json({"error": "Expected mood or delta"}, 400)
                return
            self.send_json({"ok": True, **mood_payload()})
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
            category = normalize_category(data.get("category"))
            if category is None:
                category = classify_memory_category(text)
            added = add_memory(text, category)
            self.send_json(
                {
                    "ok": True,
                    "added": added,
                    "category": category,
                    "memories": list_memories(),
                }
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

        recent_context = recent_history()
        messages = build_messages_with(
            {"role": "user", "content": compose_user_message(text)}
        )
        full = []
        pending = ""
        tagged_facts = []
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
                    pending, safe = filter_reply_chunk(
                        pending, delta, on_fact=tagged_facts.append
                    )
                    if safe:
                        full.append(safe)
                        emit({"delta": safe})
            pending, safe = filter_reply_chunk(
                pending, "", flush=True, on_fact=tagged_facts.append
            )
            if safe:
                full.append(safe)
                emit({"delta": safe})
        except Exception as exc:  # Ollama down, model missing, etc.
            emit({"error": f"Couldn't reach Ollama: {exc}"})
            return

        reply = "".join(full)
        record_turn(text, reply)
        emit({"done": True})
        threading.Thread(
            target=process_turn_memories,
            args=(text, recent_context, tagged_facts),
            daemon=True,
        ).start()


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
    mood = load_mood()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    threading.Thread(target=warm_up_model, daemon=True).start()
    print(f"KNOX web interface running at http://{HOST}:{PORT}")
    print(
        f"Model: {MODEL}  Decision model: {DECISION_MODEL}  "
        f"({memory_count} memories loaded, mood {mood:+d}, Ctrl+C to stop)"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
