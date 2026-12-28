#!/usr/bin/env python3
"""Knox main entry point.

Run:
    .venv/bin/python Code/main.py
Then open http://127.0.0.1:8765 in a browser.

This is the main program loop. It only calls the simple Arduino-style
functions from `server.py`.
"""

import sys
from pathlib import Path

# Add Code/ to Python's import path so `import server` works from any folder.
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

# `server` gives us all the easy functions: Ollama_start(), Server_start(), etc.
import server  # noqa: E402


def take_text():
    """Take one line of text from the user."""
    return input("You: ").strip()


def send_text(text):
    """Send text to Ollama and return the reply."""
    return server.Ollama_chat(text)


def print_reply(reply):
    """Print Knox's reply."""
    print(f"Knox: {reply}")


# ---- STT / TTS placeholders ------------------------------------------------
def mic_pressed():
    """Return True once if the MIC button was pressed, then reset."""
    return server.Mic_pressed()


def take_speech():
    """STT placeholder: record from the microphone and return text."""
    return server.Whisper_listen()


def speak_reply(reply):
    """TTS placeholder: speak Knox's reply out loud."""
    return server.Piper_speak(reply)


# Keep the old name as a simple alias.
feed_text = send_text


def chat_loop():
    """Very simple chat loop: start Ollama, take text or speech, send it, reply."""
    server.Ollama_start()
    server.Whisper_start()
    server.Piper_start()
    while True:
        try:
            if mic_pressed():
                # MIC button was pressed: listen with Whisper.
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


def main():
    """Start the Knox web interface and keep it running until Ctrl+C."""
    # Start Ollama first so the model is ready before the web server opens.
    server.Ollama_start()

    # Prepare saved state and the web server.
    web_server = server.Server_start()

    # Discover and start enabled plug-in modules (Piper, Whisper, camera, etc.).
    server.Modules_start()

    # STT placeholder: server.Whisper_start()
    # TTS placeholder: server.Piper_start()

    # Keep handling web requests until the user presses Ctrl+C.
    try:
        server.Server_serve(web_server)
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.Modules_stop()
        server.Server_stop(web_server)


# This check is true only when this file is run directly, not when imported.
if __name__ == "__main__":
    if "--chat" in sys.argv:
        chat_loop()
    else:
        main()
