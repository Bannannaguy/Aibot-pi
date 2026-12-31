"""High-level Knox backend.

This module is the single place that connects chat state, memory, mood, and
Ollama. Future interfaces (web UI, cameras, Piper TTS, Whisper STT) can call
these functions instead of talking to the lower-level modules directly.
"""

import threading

# A leading dot (`.`) means "import from the same knox package".
from . import config, memory, mood, ollama

PROMPT_FILE = config.PROMPT_FILE

# Multiple web requests can call these functions at once. A lock makes sure
# only one thread reads/changes _state at a time, so the chat history cannot
# get scrambled or lost.
_lock = threading.Lock()
_state = {
    "system_prompt": config.DEFAULT_PROMPT,  # system instructions for the model
    "history": [],  # list of {"role": "user"/"assistant", "content": "..."}
    # Counts background memory jobs still running. The web page polls this so
    # it knows when new memories are ready to show.
    "pending_updates": 0,
}


def initialize():
    """Load the saved prompt, memories, and mood at startup."""
    load_system_prompt()
    memory_count = memory.load_memories()
    mood_value = mood.load_mood()
    return {"memories": memory_count, "mood": mood_value}


def load_system_prompt():
    """Read the prompt file into _state, or keep the default if it is missing."""
    try:
        text = PROMPT_FILE.read_text(encoding="utf-8").strip()
        if text:
            with _lock:
                _state["system_prompt"] = text
    except FileNotFoundError:
        # No prompt file yet is fine; config.DEFAULT_PROMPT is already loaded.
        pass


def save_system_prompt(text):
    """Write the prompt to disk so it is remembered after a restart."""
    # parents=True creates the prompts/ folder if it does not exist yet.
    PROMPT_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROMPT_FILE.write_text(text, encoding="utf-8")


def apply_system_prompt(text):
    """Save a new system prompt and start a fresh conversation."""
    with _lock:
        _state["system_prompt"] = text
        _state["history"] = []
    save_system_prompt(text)


def get_system_prompt():
    with _lock:
        return _state["system_prompt"]


def get_history():
    # Copy each message dict so callers cannot accidentally edit our live state.
    with _lock:
        return [dict(message) for message in _state["history"]]


def reset_history():
    with _lock:
        _state["history"] = []


def get_pending_updates():
    with _lock:
        return _state["pending_updates"]


def _increment_pending_updates():
    with _lock:
        _state["pending_updates"] += 1


def _decrement_pending_updates():
    with _lock:
        _state["pending_updates"] = max(0, _state["pending_updates"] - 1)


def get_state_payload():
    """Return all JSON data the web page needs when it first loads."""
    # Copy values out while holding the lock, then build the response after
    # releasing it. That keeps the lock held for as short a time as possible.
    with _lock:
        prompt = _state["system_prompt"]
        history = [dict(message) for message in _state["history"]]
        pending = _state["pending_updates"]
    mood_value = mood.get_mood()
    return {
        "model": config.MODEL,
        "decision_model": config.DECISION_MODEL,
        "system_prompt": prompt,
        "history": history,
        "mood": mood_value,
        "mood_label": mood.mood_label(mood_value),
        "mood_min": config.MOOD_MIN,
        "mood_max": config.MOOD_MAX,
        "pending_updates": pending,
    }


def get_mood_payload():
    return mood.mood_payload(pending=get_pending_updates())


def get_mood():
    return mood.get_mood()


def set_mood(value):
    return mood.set_mood(value)


def adjust_mood(delta):
    return mood.adjust_mood(delta)


def get_memories_payload():
    return {
        "memories": memory.list_memories(),
        "categories": memory.categories_payload(),
    }


def add_memory(text, category=None):
    category = memory.normalize_category(category)
    if category is None:
        category = memory.classify_memory_category(text)
    added = memory.add_memory(text, category)
    return {
        "ok": True,
        "added": added,
        "category": category,
        "memories": memory.list_memories(),
    }


def delete_memory(text):
    removed = memory.delete_memory(text) if text else False
    return {
        "ok": True,
        "removed": removed,
        "memories": memory.list_memories(),
    }


def recent_history(limit=4):
    # Negative slicing ([-limit:]) returns the last `limit` items.
    with _lock:
        return [dict(message) for message in _state["history"][-limit:]]


def record_turn(user_text, assistant_text):
    """Remember one user message and Knox's reply for future context."""
    with _lock:
        _state["history"].append({"role": "user", "content": user_text})
        _state["history"].append({"role": "assistant", "content": assistant_text})
        # Keep only the newest MAX_HISTORY messages so the prompt stays small.
        _state["history"] = _state["history"][-config.MAX_HISTORY :]


def record_assistant_message(assistant_text):
    """Add an unsolicited Knox message to normal chat history."""
    text = " ".join(str(assistant_text or "").split()).strip()
    if not text:
        return
    with _lock:
        _state["history"].append({"role": "assistant", "content": text})
        _state["history"] = _state["history"][-config.MAX_HISTORY :]


def build_messages_with(extra):
    """Build the full message list sent to Ollama.

    Ollama expects a list of role/content dictionaries: the system prompt
    first, then earlier conversation messages, then the new user message.
    """
    with _lock:
        return (
            [{"role": "system", "content": _state["system_prompt"]}]
            + list(_state["history"][-config.MAX_HISTORY :])
            + [extra]
        )


def compose_user_message(text):
    """Attach relevant saved memories and current mood to a user message."""
    with _lock:
        recent = [
            message["content"]
            for message in _state["history"][-6:]
            if message["role"] == "user"
        ]
    memories = memory.relevant_memories("\n".join(recent + [text]))
    mood_value = mood.get_mood()
    mood_line = (
        f"[Knox's current mood: {mood_value:+d}/5 ({mood.mood_label(mood_value)})]"
    )
    prefix = ""
    if memories:
        lines = "\n".join(
            f"- [{config.MEMORY_CATEGORY_LABELS.get(m['category'], m['category'])}] "
            f"{m['text']}"
            for m in memories
        )
        prefix = (
            "[Saved memories about the user (use naturally when relevant):\n"
            f"{lines}]\n"
        )
    return f"{prefix}{mood_line}\n\n{text}"


def _run_turn_updates(user_text, recent_messages, tagged_facts):
    """Background job: decide and save memories after a reply is finished."""
    try:
        memory.process_turn_memories(user_text, recent_messages, tagged_facts)
    finally:
        # finally always runs, even if saving memories fails, so the
        # pending counter never gets stuck above zero.
        _decrement_pending_updates()


def _run_mood_update(user_text):
    """Background job: ask the local decision model for sentiment fallback."""
    try:
        delta = mood.decide_mood_delta(user_text)
        if delta:
            mood.adjust_mood(delta)
    except Exception as exc:
        # Sentiment fallback must never break a chat turn.
        print(f"Warning: background mood update failed: {exc}")
    finally:
        _decrement_pending_updates()


def schedule_mood_update(user_text):
    """Schedule a background sentiment check when keyword rules were neutral."""
    _increment_pending_updates()
    threading.Thread(
        target=_run_mood_update,
        args=(user_text,),
        daemon=True,
    ).start()


def stream_chat_response(user_text):
    """Yield stream events for one user chat turn.

    This is a generator: `yield` sends a small piece of data back to the
    caller immediately, then pauses until the caller asks for the next piece.

    Events are dictionaries:
        {"delta": "..."}  for streamed reply text
        {"error": "..."}  if Ollama could not be reached
        {"done": True}    when the turn is complete
    """
    text = str(user_text).strip()
    if not text:
        yield {"error": "Empty message"}
        return

    # Update mood and save clear facts right away, before asking the model.
    # This keeps them instant and independent of the chat reply.
    mood_delta = mood.heuristic_mood_delta(text)
    if mood_delta:
        mood.adjust_mood(mood_delta)
    else:
        # Keyword sentiment found nothing: let the local decision model check
        # in the background. pending_updates lets the UI poll for the result.
        schedule_mood_update(text)
    memory.save_heuristic_memory(text)

    # Snapshot recent messages before this turn is added, so the background
    # memory job can use the conversation as context.
    recent_context = recent_history()
    messages = build_messages_with(
        {"role": "user", "content": compose_user_message(text)}
    )
    full = []  # collected reply pieces, joined at the end for history
    pending = ""  # partial "[REMEMBER: ..." tag kept between chunks
    tagged_facts = []  # facts Knox wrote in [REMEMBER: ...] tags
    try:
        for delta in ollama.stream_chat(messages):
            # Replies can contain hidden [REMEMBER: ...] tags. filter_reply_chunk
            # removes them and returns only safe text to show the user.
            pending, safe = memory.filter_reply_chunk(
                pending, delta, on_fact=tagged_facts.append
            )
            if safe:
                full.append(safe)
                yield {"delta": safe}
        # flush=True handles a tag at the very end of the stream.
        pending, safe = memory.filter_reply_chunk(
            pending, "", flush=True, on_fact=tagged_facts.append
        )
        if safe:
            full.append(safe)
            yield {"delta": safe}
    except Exception as exc:
        yield {"error": f"Couldn't reach Ollama: {exc}"}
        return

    reply = "".join(full)
    record_turn(text, reply)
    _increment_pending_updates()
    # Save memories in a background thread so the reply finishes immediately.
    # daemon=True means this thread will not stop Python from exiting.
    threading.Thread(
        target=_run_turn_updates,
        args=(text, recent_context, tagged_facts),
        daemon=True,
    ).start()
    yield {"done": True}


def get_reply(user_text):
    """Return the full reply text for one turn (for voice/TTS or other clients).

    The web UI uses stream_chat_response() so text appears as it is generated.
    Voice modules and simple scripts can use this helper when they just want
    the finished reply as one string.
    """
    parts = []
    for event in stream_chat_response(user_text):
        if "delta" in event:
            parts.append(event["delta"])
        elif "error" in event:
            raise RuntimeError(event["error"])
    return "".join(parts)
