"""Ollama client: chat streaming, decision-model JSON calls, and warm-up."""

import json
import re

import httpx
import ollama

from . import config

# Reuse one HTTP connection pool so each chat request doesn't pay for a new
# TCP connection to Ollama, and fail fast if Ollama isn't reachable.
# The timeout allows up to 300 seconds for a reply, but only 5 seconds to
# connect (so a stopped Ollama server fails quickly).
client = ollama.Client(
    host=config.OLLAMA_HOST,
    timeout=httpx.Timeout(300.0, connect=5.0),
)


def parse_json_object(content):
    """Parse a JSON object from model output, tolerating code fences/text.

    Small models sometimes wrap JSON in ```json ... ``` or add a sentence
    before/after it. This function tries strict JSON first, then extracts the
    outer { ... } part.
    """
    if not content:
        return None
    text = str(content).strip()
    if text.startswith("```"):
        # Remove markdown code fences if the model added them.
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


def stream_chat(messages):
    """Yield text chunks from the main Knox chat model.

    This is a Python generator: each `yield` hands one piece of the reply to
    the caller as soon as Ollama sends it, so the web page can show text while
    the model is still writing.
    """
    for chunk in client.chat(
        model=config.MODEL,
        messages=messages,
        stream=True,
        keep_alive=config.KEEP_ALIVE,
        options=config.MODEL_OPTIONS,
    ):
        delta = chunk.get("message", {}).get("content", "")
        if delta:
            yield delta


def ask_json_model(system_prompt, user_prompt):
    """Ask the decision model for a JSON response, returning None on failure."""
    try:
        response = client.chat(
            model=config.DECISION_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            format="json",
            keep_alive=config.KEEP_ALIVE,
            options=config.DECISION_OPTIONS,
        )
    except Exception as exc:
        print(f"Warning: memory decision model failed: {exc}")
        return None
    content = response.get("message", {}).get("content", "")
    data = parse_json_object(content)
    if data is None:
        print(f"Warning: memory decision model returned invalid JSON: {content!r}")
    return data


def warm_up_model():
    """Preload the chat model into Ollama so the first reply is fast."""
    try:
        # Generating one token with an empty prompt forces Ollama to load the
        # model now instead of waiting for the user's first message.
        client.generate(
            model=config.MODEL,
            prompt="",
            keep_alive=config.KEEP_ALIVE,
            options={**config.MODEL_OPTIONS, "num_predict": 1},
        )
        print(f"Model {config.MODEL} is loaded and ready.")
    except Exception as exc:
        print(f"Warning: could not preload {config.MODEL} from Ollama: {exc}")
