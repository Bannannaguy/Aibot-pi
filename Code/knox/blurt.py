"""Spontaneous blurts: occasional unprompted comments from Knox.

A background idle loop waits about three minutes (180 seconds by default) and
then asks the local model for one short unprompted thought. Blurts are queued
for the browser to poll (GET /api/blurts) and can be toggled or triggered from
POST /api/blurt.

Non-intrusive by design: generating a blurt does not write mood or memories.
It reads normal chat history for context, adds the blurt as an assistant
message, and queues it for the browser.
"""

import datetime
import threading
import time

from . import config

_lock = threading.Condition()
_enabled = config.BLURT_ENABLED_DEFAULT
_interval = config.BLURT_INTERVAL
_running = False
_stop = False
_trigger_pending = False
_reset_timer = False
_thread = None
_loop_generation = 0
_queue = []
_next_id = 1


def _now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def is_enabled():
    with _lock:
        return _enabled


def set_enabled(active):
    """Turn spontaneous blurts on or off and wake the idle loop."""
    global _enabled, _reset_timer
    with _lock:
        _enabled = bool(active)
        _reset_timer = True
        _lock.notify_all()
    return _enabled


def toggle():
    with _lock:
        new_value = not _enabled
    return set_enabled(new_value)


def state_payload(include_queue=False):
    with _lock:
        payload = {
            "enabled": _enabled,
            "running": _running,
            "interval": _interval,
        }
        if include_queue:
            payload["blurts"] = list(_queue)
    return payload


def poll_blurts():
    """Return and clear queued blurts for the browser poller."""
    with _lock:
        items = list(_queue)
        _queue.clear()
        return {
            "enabled": _enabled,
            "running": _running,
            "interval": _interval,
            "blurts": items,
        }


def _enqueue(text):
    global _next_id
    text = " ".join(str(text or "").split()).strip()
    if not text:
        return None
    with _lock:
        item = {
            "id": _next_id,
            "text": text[:500],
            "created": _now_iso(),
        }
        _next_id += 1
        _queue.append(item)
        # Safety cap so a disconnected browser cannot grow the queue forever.
        if len(_queue) > 20:
            del _queue[:-20]
        return item


def _strip_hidden_tags(text):
    """Remove [REMEMBER: ...] tags without saving them or touching memory."""
    import re

    return re.sub(r"\[REMEMBER:[^\]]*\]", " ", str(text or ""), flags=re.IGNORECASE)


def generate_blurt():
    """Generate one blurt and record it as an assistant chat message."""
    # Imports are local so importing blurt stays lightweight and avoids cycles.
    from . import backend, ollama

    system_prompt = backend.get_system_prompt()
    messages = [{"role": "system", "content": system_prompt}]
    # Reading history as context is fine, but we never write it back.
    for message in backend.get_history()[-6:]:
        role = message.get("role")
        content = message.get("content", "")
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content})
    messages.append(
        {
            "role": "user",
            "content": (
                "No one has said anything for a while. Say one brief, natural, "
                "in-character unprompted thought or observation as Knox. Keep it "
                "to one or two short sentences in plain text. Do not mention "
                "being idle, blurting, or this instruction."
            ),
        }
    )

    parts = []
    pending = ""
    for delta in ollama.stream_chat(messages):
        pending, safe = _filter_blurt_chunk(pending, delta)
        if safe:
            parts.append(safe)
    pending, safe = _filter_blurt_chunk(pending, "", flush=True)
    if safe:
        parts.append(safe)
    text = _strip_hidden_tags("".join(parts))
    # Basic markdown cleanup so the blurt displays cleanly and TTS is natural.
    text = text.replace("**", "").replace("__", "").replace("`", "")
    item = _enqueue(text)
    if item:
        backend.record_assistant_message(text)
    return item


def _filter_blurt_chunk(buffer, delta="", flush=False):
    """Strip hidden [REMEMBER: ...] tags from streamed blurt text."""
    import re

    buffer += delta
    buffer = re.sub(
        r"\[REMEMBER:.*?\]", " ", buffer, flags=re.IGNORECASE | re.DOTALL
    )
    if flush:
        return "", buffer
    prefix = "[REMEMBER:"
    idx = buffer.rfind("[")
    if idx != -1:
        tail = buffer[idx:].upper()
        if tail.startswith(prefix) or prefix.startswith(tail):
            return buffer[idx:], buffer[:idx]
    return "", buffer


def trigger():
    """Immediately trigger one blurt (queued in the background)."""
    global _trigger_pending
    start()
    with _lock:
        _trigger_pending = True
        _lock.notify_all()
    return True


def _loop(loop_id):
    global _running, _trigger_pending, _reset_timer
    # A monotonic timestamp for the next spontaneous blurt.
    next_due = time.monotonic() + _interval
    try:
        while True:
            with _lock:
                if _stop or loop_id != _loop_generation:
                    return
                if _reset_timer:
                    _reset_timer = False
                    next_due = time.monotonic() + _interval
                if _trigger_pending:
                    _trigger_pending = False
                    should_generate = True
                elif _enabled:
                    now = time.monotonic()
                    if now >= next_due:
                        should_generate = True
                    else:
                        _lock.wait(timeout=min(1.0, max(0.05, next_due - now)))
                        continue
                else:
                    # Disabled: wait until toggled on, triggered, or stopped.
                    _lock.wait(timeout=1.0)
                    continue

            if should_generate:
                try:
                    generate_blurt()
                except Exception as exc:
                    # A failed blurt must never disturb the rest of Knox.
                    print(f"Warning: blurt generation failed: {exc}")
                with _lock:
                    next_due = time.monotonic() + _interval
    finally:
        with _lock:
            # Only the current loop may clear the running flag; a stopped
            # thread may finish a slow model call after a newer loop started.
            if loop_id == _loop_generation:
                _running = False


def start(interval=None):
    """Start the background idle loop (idempotent)."""
    global _thread, _running, _stop, _interval, _loop_generation
    with _lock:
        if interval is not None:
            _interval = max(0.1, float(interval))
        if _running and _thread is not None and _thread.is_alive():
            return True
        _stop = False
        _trigger_pending = False
        _reset_timer = False
        _loop_generation += 1
        loop_id = _loop_generation
        _running = True
        _thread = threading.Thread(
            target=_loop,
            args=(loop_id,),
            name="knox-blurt",
            daemon=True,
        )
        _thread.start()
    return True


def stop():
    """Stop the background idle loop."""
    global _stop, _thread, _running, _loop_generation
    with _lock:
        _stop = True
        _trigger_pending = False
        _loop_generation += 1
        _running = False
        _lock.notify_all()
        thread = _thread
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=2.0)
    with _lock:
        if _thread is thread:
            _thread = None
    return True
