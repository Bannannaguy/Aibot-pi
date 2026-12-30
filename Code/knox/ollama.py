"""Ollama client: chat streaming, decision-model JSON calls, and warm-up.

Easy named functions in this file:
    Ollama_start()  -> make sure Ollama is running and load the chat model
    Ollama_stop()   -> unload Knox models from memory (does not stop Ollama)
"""

import json
import re
import shutil
import subprocess
import threading
import time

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

# Mood, memory, and category checks all use the same small decision model.
# Serialize those background calls so one Pi does not load/run overlapping
# JSON jobs and unnecessarily delay the main chat model.
_decision_lock = threading.Lock()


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
        think=False,
        keep_alive=config.KEEP_ALIVE,
        options=config.MODEL_OPTIONS,
    ):
        delta = chunk.get("message", {}).get("content", "")
        if delta:
            yield delta


def ask_json_model(system_prompt, user_prompt):
    """Ask the decision model for a JSON response, returning None on failure."""
    try:
        with _decision_lock:
            response = client.chat(
                model=config.DECISION_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                format="json",
                # Keep the model resident while Knox is running.
                keep_alive=config.KEEP_ALIVE,
                # Reasoning-capable models can expose a hidden thinking stream;
                # decision calls only need the short JSON answer, so disable it.
                think=False,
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
    """Preload the chat model into Ollama so the first reply is fast.

    Returns True if the model loaded, or False if Ollama could not be reached.
    """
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
        return True
    except Exception as exc:
        print(f"Warning: could not preload {config.MODEL} from Ollama: {exc}")
        return False


# ---- Simple Arduino-style named functions ----------------------------------
def _ollama_is_running():
    """Return True if the Ollama server answers, False otherwise."""
    try:
        # client.list() asks Ollama for its installed models. If Ollama is not
        # running, this raises an exception and we return False.
        client.list()
        return True
    except Exception:
        return False


def _launch_ollama_server():
    """Start `ollama serve` in the background if the command is installed."""
    ollama_program = shutil.which("ollama")
    if not ollama_program:
        print("Warning: 'ollama' command was not found on PATH.")
        return False

    print("Starting Ollama server in the background...")
    try:
        # Popen starts a program without waiting for it to finish. Sending its
        # output to DEVNULL hides noisy logs, and start_new_session detaches it
        # so it keeps running after this Python script ends.
        subprocess.Popen(
            [ollama_program, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except OSError as exc:
        print(f"Warning: could not start Ollama: {exc}")
        return False


def Ollama_start(wait_seconds=15):
    """Make sure Ollama is running and load Knox's chat model.

    Call this once at the start of a script:

        import server
        server.Ollama_start()

    Returns True if Ollama is ready, or False if it could not start.
    """
    if not _ollama_is_running():
        if not _launch_ollama_server():
            return False
        # Wait for the background server to open its port. Check every half
        # second until `wait_seconds` runs out.
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            if _ollama_is_running():
                break
            time.sleep(0.5)
        else:
            print(f"Warning: Ollama did not respond after {wait_seconds} seconds.")
            return False

    # Ask Ollama to load the chat model into RAM now so the first chat is fast.
    return warm_up_model()


def Ollama_stop():
    """Unload Knox's models from Ollama memory.

    This does not shut down the Ollama service; it only frees RAM. The next
    chat request or Ollama_start() loads the model again.

    Returns True if both models unloaded without errors.
    """
    all_ok = True
    # keep_alive=0 tells Ollama "do not keep this model loaded after this call".
    for model_name in (config.MODEL, config.DECISION_MODEL):
        try:
            client.generate(
                model=model_name,
                prompt="",
                keep_alive=0,
                options={"num_predict": 1},
            )
        except Exception as exc:
            print(f"Warning: could not unload {model_name}: {exc}")
            all_ok = False
    if all_ok:
        print("Ollama models unloaded from memory.")
    return all_ok


# Lowercase aliases for people who prefer Python snake_case names.
ollama_start = Ollama_start
ollama_stop = Ollama_stop
