#!/usr/bin/env python3
"""Knox main entry point.

Run:
    .venv/bin/python Code/main.py
Then open http://127.0.0.1:8765 in a browser.

This is the main program loop. It only calls the simple Arduino-style
functions from `server.py`.
"""

import importlib
import os
import sys
from pathlib import Path

# Add Code/ to Python's import path so `import server` works from any folder.
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

# `server` gives us all the easy functions: Ollama_start(), Server_start(), etc.
import server  # noqa: E402

# Optional explicit module lifecycle switch. By default modules are
# auto-discovered from Code/knox/modules/. Set KNOX_EXPLICIT_MODULES=1 and
# KNOX_MODULES=my_module,other_module to import and start only those modules
# through Module_start() / Module_stop().
USE_EXPLICIT_MODULES = os.environ.get(
    "KNOX_EXPLICIT_MODULES", "0"
).strip().lower() in {"1", "true", "yes", "on"}
EXPLICIT_MODULE_NAMES = tuple(
    name.strip()
    for name in os.environ.get("KNOX_MODULES", "").split(",")
    if name.strip()
)


def Module_start(module):
    """Explicitly start one module through the shared server wrapper."""
    return server.Module_start(module)


def Module_stop(module):
    """Explicitly stop one module through the shared server wrapper."""
    return server.Module_stop(module)


def _start_explicit_modules():
    """Import only the named module files and start each explicitly."""
    started = []
    if not EXPLICIT_MODULE_NAMES:
        print(
            "Explicit module mode is on but KNOX_MODULES is empty; "
            "no plug-in modules started."
        )
        return started
    for name in EXPLICIT_MODULE_NAMES:
        try:
            imported = importlib.import_module(f"knox.modules.{name}")
            instance = getattr(imported, "MODULE", None)
            if instance is None:
                raise RuntimeError("module file has no MODULE instance")
            Module_start(instance)
            started.append(instance)
        except Exception as exc:
            print(f"Warning: explicit module {name} failed to start: {exc}")
    print(
        "Modules (explicit): "
        + (", ".join(getattr(m, "name", "?") for m in started) or "none")
    )
    return started


def take_text():
    """Take one line of text from the user."""
    return input("You: ").strip()


def send_text(text):
    """Send text to Ollama and return the reply."""
    return server.Ollama_chat(text)


def print_reply(reply):
    """Print Knox's reply."""
    print(f"Knox: {reply}")


def mic_pressed():
    """Return True once if the MIC button was pressed, then reset."""
    return server.Mic_pressed()


def take_speech():
    """Record from the microphone and return the recognized text."""
    return server.Whisper_listen()


def speak_reply(reply):
    """Speak Knox's reply out loud."""
    return server.Piper_speak(reply)


# Keep the old name as a simple alias.
feed_text = send_text


def chat_loop():
    """Simple loop: start Ollama, take text or speech, send it, reply."""
    server.Ollama_start()
    server.Whisper_start()
    server.Piper_start()
    try:
        while True:
            try:
                if mic_pressed():
                    print("Listening...")
                    text = take_speech()
                else:
                    text = take_text()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not text:
                break
            reply = send_text(text)
            print_reply(reply)
            speak_reply(reply)
    finally:
        # Unload models on normal exit and Ctrl+C so RAM is freed.
        server.Ollama_stop()


def main():
    """Start the Knox web interface and keep it running until Ctrl+C."""
    # Prepare saved state and the web server.
    web_server = server.Server_start()
    explicit_started = []

    try:
        # Make sure Ollama is running and load the chat model.
        server.Ollama_start()

        # Start plug-in modules either by explicit imports or auto-discovery.
        if USE_EXPLICIT_MODULES:
            explicit_started = _start_explicit_modules()
        else:
            server.Modules_start()

        # Start the background spontaneous-blurt idle loop.
        server.Blurt_start()

        # Load speech-to-text (Whisper) and text-to-speech (Piper).
        server.Whisper_start()
        server.Piper_start()

        # Keep handling web requests until the user presses Ctrl+C.
        server.Server_serve(web_server)
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        # Clean up in reverse order: background loops, modules, hardware,
        # web server, then unload Ollama models (keep_alive=0).
        server.Blurt_stop()
        if USE_EXPLICIT_MODULES:
            for module in explicit_started:
                try:
                    Module_stop(module)
                except Exception as exc:
                    print(f"Warning: could not stop module: {exc}")
        else:
            server.Modules_stop()
        server.Camera_stop()
        server.Server_stop(web_server)
        server.Ollama_stop()


# This check is true only when this file is run directly, not when imported.
if __name__ == "__main__":
    if "--chat" in sys.argv:
        chat_loop()
    else:
        main()
