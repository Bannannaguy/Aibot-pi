#!/usr/bin/env python3
"""Knox server: one easy place to find all the main functions.

This file is like an Arduino library's main header: you import `server` and
call simple functions to talk to Ollama, use memories, use mood, and use
speech-to-text (Whisper) or text-to-speech (Piper).

Run the web server:
    .venv/bin/python Code/server.py

Or use it from another Python file (Arduino-style function names):
    import sys
    sys.path.insert(0, "Code")
    import server

    server.Ollama_start()
    reply = server.Ollama_chat("Hello Knox")
    server.Piper_speak(reply)

    path = server.Whisper_record(seconds=5)       # record from microphone
    text = server.Whisper_transcribe(path)        # speech to text

The short names (chat, speak, listen) also still work.
"""

import sys
import threading
from pathlib import Path

# Running `python Code/server.py` puts Code/ on Python's import path, but
# adding it here too lets other scripts import this file from any folder.
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

# These are the lower-level parts of Knox. The functions below wrap them in
# simpler names and keep the details in one place.
from knox import (  # noqa: E402
    backend,
    blurt,
    camera,
    config,
    html_server,
    memory,
    modules,
    mood,
    ollama,
    stt,
    tts,
)

# Make sure the saved prompt, memories, and mood are loaded only once, even if
# functions are called from several threads.
_init_lock = threading.Lock()
_initialized = False

# Set when the web page's MIC button is pressed (handled by /api/voice/listen).
_mic_lock = threading.Lock()
_mic_pressed = False


def initialize():
    """Load saved prompt, memories, and mood from disk (only once).

    Returns a small summary dictionary like:
        {"memories": 3, "mood": 0}
    """
    global _initialized
    with _init_lock:
        if not _initialized:
            summary = backend.initialize()
            _initialized = True
            return summary
        # Already loaded: report the current numbers without reloading files.
        return {
            "memories": len(memory.list_memories()),
            "mood": mood.get_mood(),
        }


# ---- Chat / Ollama ---------------------------------------------------------
def chat(message):
    """Send one message to Ollama and return Knox's full reply as text.

    This also updates mood and saves memories, just like the web page does.

    Example:
        reply = server.chat("What tools do you like?")
    """
    initialize()
    # backend.get_reply() collects all streamed chunks into one string.
    return backend.get_reply(message)


def chat_with_ollama(message):
    """Same as chat(). Kept as a more descriptive name."""
    return chat(message)


def stream_chat(message):
    """Send a message and yield reply text pieces as Ollama writes them.

    Use this when you want live text (for example, a voice module that starts
    speaking sentence by sentence):

        for piece in server.stream_chat("Tell me a joke"):
            print(piece, end="", flush=True)
    """
    initialize()
    for event in backend.stream_chat_response(message):
        if "delta" in event:
            yield event["delta"]
        elif "error" in event:
            raise RuntimeError(event["error"])


def stream_chat_with_ollama(message):
    """Same as stream_chat(). More descriptive alias."""
    yield from stream_chat(message)


def reset_chat():
    """Forget the current conversation history (prompt/memories stay)."""
    initialize()
    backend.reset_history()


def get_history():
    """Return the conversation history as a list of role/content dictionaries."""
    initialize()
    return backend.get_history()


# ---- Memories --------------------------------------------------------------
def get_memories():
    """Return all saved memories as a list of dictionaries."""
    initialize()
    return memory.list_memories()


def remember(text, category=None):
    """Save a memory.

    Args:
        text: The fact to remember.
        category: Optional one of the twenty memory categories (for example
                  "short_term", "personal", "preferences", "routine",
                  "projects", "pets", "important_dates", or "general").
                  If omitted it is auto-classified.

    Returns:
        True if a new memory was saved, False if it was empty or a duplicate.
    """
    initialize()
    result = backend.add_memory(text, category)
    return result["added"]


def forget(text):
    """Delete a memory that matches `text`. Returns True if one was removed."""
    initialize()
    result = backend.delete_memory(text)
    return result["removed"]


def find_memories(query, limit=6):
    """Return saved memories matching `query` by keyword, synonym, or typo."""
    initialize()
    return memory.relevant_memories(query, limit=limit)


# ---- Mood ------------------------------------------------------------------
def get_mood():
    """Return Knox's current mood from -5 (mad) to +5 (happy)."""
    initialize()
    return mood.get_mood()


def set_mood(value):
    """Set Knox's mood to a number from -5 to +5 and save it to disk."""
    initialize()
    return mood.set_mood(value)


def change_mood(delta):
    """Nudge Knox's mood by delta (-2 to +2) and save it to disk."""
    initialize()
    return mood.adjust_mood(delta)


# ---- Prompt / state --------------------------------------------------------
def get_system_prompt():
    """Return the current system prompt text."""
    initialize()
    return backend.get_system_prompt()


def set_system_prompt(text):
    """Save a new system prompt and start a fresh conversation."""
    initialize()
    backend.apply_system_prompt(str(text).strip())


def get_state():
    """Return all state the web page needs (model, prompt, history, mood)."""
    initialize()
    return backend.get_state_payload()


# ---- Microphone button -----------------------------------------------------
def _Mic_mark_pressed():
    """Remember that the MIC button was pressed."""
    global _mic_pressed
    with _mic_lock:
        _mic_pressed = True


def Mic_pressed():
    """Return True once if the MIC button was pressed, then reset."""
    global _mic_pressed
    with _mic_lock:
        if not _mic_pressed:
            return False
        _mic_pressed = False
        return True


mic_pressed = Mic_pressed


# ---- Text-to-speech (Piper) ------------------------------------------------
def speak(text, output_path=None, play=True):
    """Say text out loud using Piper TTS.

    Args:
        text: Words to speak.
        output_path: Optional path to save the WAV file instead of deleting it.
        play: Set False to only save the WAV file and not play it.

    Example:
        server.speak("Hello, I am Knox.")
    """
    return tts.speak(text, output_path=output_path, play=play)


def synthesize_to_wav(text, output_path):
    """Create a WAV audio file from text without playing it."""
    return tts.synthesize_to_wav(text, output_path)


def play_wav(path):
    """Play an existing WAV file through the speakers."""
    return tts.play_wav(path)


# ---- Speech-to-text (Whisper) ----------------------------------------------
def listen(audio_path=None, seconds=5):
    """Turn speech into text.

    If audio_path is given, transcribe that audio file.
    If audio_path is None, record `seconds` seconds from the microphone and
    transcribe the recording.

    Example:
        text = server.listen("voice_note.wav")
        text = server.listen()             # record 5 seconds from the mic
    """
    return stt.listen(audio_path=audio_path, seconds=seconds)


def transcribe(audio_path):
    """Transcribe an existing audio file to text with Whisper."""
    return stt.transcribe(audio_path)


def record_audio(output_path, seconds=5):
    """Record from the microphone to a WAV file using arecord."""
    return stt.record_audio(output_path, seconds=seconds)


def listen_and_reply(audio_path=None, seconds=5, talk_back=True):
    """Full voice turn: hear speech, ask Knox, optionally speak the reply.

    Returns:
        (user_text, reply_text)

    Example:
        heard, reply = server.listen_and_reply("question.wav")
    """
    user_text = listen(audio_path=audio_path, seconds=seconds)
    if not user_text:
        return "", ""
    reply = chat(user_text)
    if talk_back:
        speak(reply)
    return user_text, reply


# Friendly alias: some people think of this as a voice chat function.
voice_chat = listen_and_reply


# ---- Named hardware/AI functions (Arduino-style) ---------------------------
# These names say which program they belong to:
#   Ollama_*  -> Ollama AI model
#   Whisper_* -> Whisper speech-to-text
#   Piper_*   -> Piper text-to-speech
# The real code and comments are in knox/ollama.py, knox/stt.py, knox/tts.py.

def Ollama_start(wait_seconds=15):
    """Start Ollama if needed and load the chat model. Returns True/False.

    Example:
        if server.Ollama_start():
            print("Ollama is ready")
    """
    return ollama.Ollama_start(wait_seconds=wait_seconds)


def Ollama_chat(message):
    """Send a message to Ollama through Knox and return the reply text.

    Same as chat(), but the name makes it clear which AI does the talking.
    """
    return chat(message)


def Ollama_stream(message):
    """Yield reply text pieces from Ollama as they are written."""
    yield from stream_chat(message)


def Ollama_stop():
    """Unload Knox's Ollama models from memory (Ollama keeps running)."""
    return ollama.Ollama_stop()


def Whisper_start():
    """Load the Whisper speech-to-text model now. Returns True when ready."""
    return stt.Whisper_start()


def Whisper_record(output_path=None, seconds=5):
    """Record from the microphone and return the WAV file path.

    With no output_path it saves to Code/recordings/recording.wav.
    """
    return stt.Whisper_record(output_path=output_path, seconds=seconds)


def Whisper_transcribe(audio_path):
    """Turn an audio file into text using Whisper."""
    return stt.Whisper_transcribe(audio_path)


def Whisper_listen(audio_path=None, seconds=5):
    """Record from the mic (or use a file) and return the recognized text."""
    return stt.Whisper_listen(audio_path=audio_path, seconds=seconds)


def Piper_start():
    """Load the Piper text-to-speech voice now. Returns True when ready."""
    return tts.Piper_start()


def Piper_speak(text, output_path=None, play=True):
    """Say text out loud using Piper text-to-speech."""
    return tts.Piper_speak(text, output_path=output_path, play=play)


def Piper_save(text, output_path="speech.wav"):
    """Save spoken text to a WAV file without playing it."""
    return tts.Piper_save(text, output_path=output_path)


def Piper_play(path):
    """Play an existing WAV file through the speakers."""
    return tts.Piper_play(path)


def Piper_stop():
    """Barge-in: interrupt current speech and cancel queued speech."""
    return tts.Piper_stop()


# Lowercase aliases in case you prefer Python snake_case names.
ollama_start = Ollama_start
ollama_chat = Ollama_chat
ollama_stream = Ollama_stream
ollama_stop = Ollama_stop
whisper_start = Whisper_start
whisper_record = Whisper_record
whisper_transcribe = Whisper_transcribe
whisper_listen = Whisper_listen
piper_start = Piper_start
piper_speak = Piper_speak
piper_save = Piper_save
piper_play = Piper_play
piper_stop = Piper_stop


# ---- Spontaneous blurts ----------------------------------------------------
def Blurt_start(interval=None):
    """Start the background spontaneous-blurt idle loop (default 180s)."""
    return blurt.start(interval=interval)


def Blurt_stop():
    """Stop the spontaneous-blurt idle loop."""
    return blurt.stop()


def Blurt_set_enabled(active):
    """Turn spontaneous blurts ON or OFF."""
    return blurt.set_enabled(active)


def Blurt_toggle():
    """Flip spontaneous blurts ON/OFF."""
    return blurt.toggle()


def Blurt_trigger():
    """Trigger one immediate blurt in the background."""
    return blurt.trigger()


def Blurt_poll():
    """Return and clear queued blurts for the web UI poller."""
    return blurt.poll_blurts()


def Blurt_state():
    """Return the current blurt enabled/running/interval state."""
    return blurt.state_payload()


blurt_start = Blurt_start
blurt_stop = Blurt_stop
blurt_set_enabled = Blurt_set_enabled
blurt_toggle = Blurt_toggle
blurt_trigger = Blurt_trigger
blurt_poll = Blurt_poll
blurt_state = Blurt_state


# ---- RAM-only camera -------------------------------------------------------
def Camera_snapshot():
    """Capture one base64 JPEG frame entirely in RAM (no disk write)."""
    return camera.snapshot_payload()


def Camera_capture():
    """Return one raw base64 JPEG string without writing to disk."""
    return camera.capture_base64()


def Camera_save(image=None, max_age_days=None, max_files=None):
    """Explicitly save a capture to disk with age/count auto-cleanup."""
    if max_age_days is not None or max_files is not None:
        # Optional custom cleanup limits for tests/scripts.
        result = camera.save_capture(image)
        camera.cleanup_captures(max_age_days=max_age_days, max_files=max_files)
        return result
    return camera.save_capture(image)


def Camera_cleanup(max_age_days=None, max_files=None):
    """Remove old/excess saved captures and return the removed paths."""
    return camera.cleanup_captures(
        max_age_days=max_age_days, max_files=max_files
    )


def Camera_stop():
    """Release the camera device if it is open."""
    return camera.stop()


camera_snapshot = Camera_snapshot
camera_capture = Camera_capture
camera_save = Camera_save
camera_cleanup = Camera_cleanup
camera_stop = Camera_stop


# ---- Modules ---------------------------------------------------------------
def Modules_start():
    """Discover, set up, and start all enabled plug-in modules."""
    return modules.initialize_modules(backend)


def Modules_stop():
    """Stop all started plug-in modules."""
    modules.shutdown_modules()


def Modules_list():
    """Return status dictionaries for all discovered modules."""
    return modules.list_modules()


def Module_start(module, app=None):
    """Explicitly set up and start one module (instance, class, or file stem)."""
    return modules.start_module(module, app if app is not None else backend)


def Module_stop(module):
    """Explicitly stop one module (instance, class, or name)."""
    return modules.stop_module(module)


# ---- Web server ------------------------------------------------------------
def Server_start():
    """Prepare Knox for the web interface and return the server object.

    Loads saved state and creates the HTTP server. Call Ollama_start() to load
    the chat model and Modules_start() to start plug-in modules.
    """
    summary = initialize()
    web_server = html_server.create_server()
    print(f"KNOX web interface running at http://{config.HOST}:{config.PORT}")
    print(
        f"Model: {config.MODEL}  Decision model: {config.DECISION_MODEL}  "
        f"({summary['memories']} memories loaded, mood {summary['mood']:+d}, "
        "Ctrl+C to stop)"
    )
    return web_server


def Server_serve(web_server):
    """Run the main web request loop until interrupted."""
    web_server.serve_forever()


def Server_stop(web_server):
    """Close the web server."""
    web_server.server_close()


def run():
    """Start the Knox web interface and keep it running until Ctrl+C.

    The main program loop itself lives in `main.py`. This helper imports it
    here (inside the function) so `import server` does not create a circular
    import.
    """
    from main import main as start_main

    return start_main()


# Lowercase aliases for people who prefer Python snake_case names.
modules_start = Modules_start
modules_stop = Modules_stop
modules_list = Modules_list
module_start = Module_start
module_stop = Module_stop
server_start = Server_start
server_serve = Server_serve
server_stop = Server_stop

# Keep `main` as an alias in case older scripts called server.main().
main = run


# This check is true only when run directly, not when imported as a library.
if __name__ == "__main__":
    run()
