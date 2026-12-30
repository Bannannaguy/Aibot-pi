"""Text-to-speech (TTS) using Piper.

TTS means "Text To Speech": it turns written words into spoken audio.
This module uses the Piper Python package and a voice model file (for example
`voices/glados/glados_piper_medium.onnx`) to create a WAV sound file, then
plays it with pw-play (PipeWire), paplay, or aplay.

Easy functions in this file:
    Piper_start()                       -> load the Piper voice model
    Piper_speak("Hello")                -> create audio and play it out loud
    Piper_save(text, path)              -> save spoken audio to a .wav file
    Piper_play(path)                    -> play an existing .wav file
    Piper_stop()                        -> barge-in: stop speech and clear queue

The voice model is loaded only the first time it is needed, because loading it
takes a moment and uses memory.
"""

import html
import io
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

from . import config, stt

# Only one voice object should be created even if two threads ask at once.
_lock = threading.Lock()
_voice = None  # filled in by load_voice(), kept loaded for faster speech

# ---- Barge-in / playback state ---------------------------------------------
# Every speak/play call captures the current generation number. Stop increments
# the generation, which cancels both the currently playing audio (its process
# is terminated) and any queued calls waiting for the playback lock.
_state_lock = threading.Lock()
_play_lock = threading.Lock()
_generation = 0
_current_process = None


def _current_generation():
    with _state_lock:
        return _generation


def _is_cancelled(generation):
    with _state_lock:
        return generation != _generation


def stop_speaking():
    """Stop current speech playback and cancel any queued speech.

    Called by POST /api/voice/stop (barge-in) or Piper_stop().
    """
    global _generation, _current_process
    with _state_lock:
        _generation += 1
        process = _current_process
        _current_process = None
    if process is not None:
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    process.kill()
        except Exception:
            pass
    return True


def is_speaking():
    """Return True while a playback process is running."""
    with _state_lock:
        process = _current_process
    return bool(process is not None and process.poll() is None)


# ---- Speech text cleanup ---------------------------------------------------
_MOOD_BRACKET_RE = re.compile(
    r"\[[^\]]*(?:\bmood\b|remember)[^\]]*\]", re.IGNORECASE
)
_MOOD_ANGLE_RE = re.compile(r"<[^>]*\bmood\b[^>]*>", re.IGNORECASE)
_MOOD_PAREN_RE = re.compile(
    r"\((?:[^)]*\bmood\b[^)]*|happy|sad|angry|pleased|neutral)\)",
    re.IGNORECASE,
)


def clean_text_for_speech(text):
    """Strip mood/memory tags and markdown before text is sent to Piper."""
    value = str(text or "")

    # Remove hidden tags and mood annotations first.
    value = _MOOD_BRACKET_RE.sub(" ", value)
    value = re.sub(r"\[REMEMBER:[^\]]*\]", " ", value, flags=re.IGNORECASE | re.DOTALL)
    value = _MOOD_ANGLE_RE.sub(" ", value)
    value = _MOOD_PAREN_RE.sub(" ", value)

    # Markdown code fences, links, and images.
    value = re.sub(r"```.*?```", " ", value, flags=re.DOTALL)
    value = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)

    # Block-level markdown.
    value = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", value)
    value = re.sub(r"(?m)^\s*>+\s?", "", value)
    value = re.sub(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+", "", value)
    value = re.sub(r"(?m)^\s*([-*_]\s*){3,}$", " ", value)

    # Inline emphasis/code/HTML.
    value = value.replace("**", "").replace("__", "").replace("~~", "")
    value = re.sub(r"`([^`]*)`", r"\1", value)
    value = re.sub(r"[`*]", "", value)
    value = re.sub(r"(?<!\w)_+|_+(?!\w)", "", value)
    value = re.sub(r"<[^>]+>", " ", value)

    # Decode entities and tidy whitespace.
    value = html.unescape(value)
    value = " ".join(value.split()).strip()
    return value


# Backwards-friendly alias for callers/tests that use a shorter name.
clean_text = clean_text_for_speech


def load_voice():
    """Load the Piper voice model once and reuse it.

    Returns the PiperVoice object. Raises RuntimeError with a helpful message
    if Piper or the voice file is missing.
    """
    global _voice
    # Double-checked locking: check first (fast), then lock and check again in
    # case another thread loaded the voice while we were waiting.
    if _voice is None:
        with _lock:
            if _voice is None:
                try:
                    # piper-tts 1.9+ uses the package name "piper_tts".
                    # Older installs used "piper", so fall back to that.
                    try:
                        from piper_tts import PiperVoice
                    except ImportError:
                        from piper import PiperVoice
                except ImportError as exc:
                    raise RuntimeError(
                        "Piper TTS is not installed. Run: "
                        ".venv/bin/pip install piper-tts"
                    ) from exc

                voice_path = Path(config.VOICE_FILE)
                if not voice_path.is_file():
                    raise RuntimeError(
                        f"Piper voice file not found: {voice_path}. "
                        "Set KNOX_VOICE to your .onnx voice file."
                    )

                print(f"Loading Piper voice: {voice_path.name}")
                # PiperVoice.load() reads the .onnx model and its .onnx.json
                # config file (Piper finds the .json next to the .onnx).
                _voice = PiperVoice.load(str(voice_path))
    return _voice


def synthesize_to_wav(text, output_path):
    """Turn cleaned text into spoken audio and save it as a WAV file.

    Args:
        text: What to say (mood tags and markdown are stripped first).
        output_path: Where to save the .wav file (str or Path).

    Returns:
        Path to the saved WAV file, or None if text was empty after cleanup.
    """
    text = clean_text_for_speech(text)
    if not text:
        return None

    voice = load_voice()
    output_path = Path(output_path)
    # Create the parent folder if it does not exist yet.
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # wave.open(..., "wb") opens a file for writing a WAV. Piper writes the
    # correct sample rate, channels, and audio frames into it.
    with wave.open(str(output_path), "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)
    return output_path


def synthesize_to_bytes(text):
    """Turn cleaned text into spoken audio and return the WAV bytes in memory.

    Useful if you want to send audio over a network or save it yourself.
    Returns b"" if text is empty after cleanup.
    """
    text = clean_text_for_speech(text)
    if not text:
        return b""

    voice = load_voice()
    # BytesIO is a file-like object that stores bytes in RAM instead of disk.
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)
    return buffer.getvalue()


def play_wav(path, generation=None):
    """Play a WAV file through the speakers, stopping promptly on barge-in.

    Prefers pw-play (PipeWire/Bluetooth default sink), then paplay
    (PulseAudio), then aplay (ALSA, common on Raspberry Pi). Returns True if a
    player command finished successfully, False otherwise.
    """
    path = str(path)
    if generation is None:
        generation = _current_generation()
    if _is_cancelled(generation):
        return False

    # shutil.which() finds a command on PATH, or returns None if missing.
    for command in ("pw-play", "paplay", "aplay"):
        player = shutil.which(command)
        if not player:
            continue
        if command == "aplay":
            args = [player, "-q", path]  # -q = quiet (no extra text output)
        else:
            args = [player, path]
        try:
            process = subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            print(f"Warning: could not play audio with {command}: {exc}")
            continue

        global _current_process
        with _state_lock:
            if generation != _generation:
                cancelled = True
            else:
                cancelled = False
                _current_process = process
        if cancelled:
            try:
                process.terminate()
            except Exception:
                pass
            return False

        try:
            while process.poll() is None:
                if _is_cancelled(generation):
                    try:
                        process.terminate()
                        process.wait(timeout=0.5)
                    except Exception:
                        try:
                            process.kill()
                        except Exception:
                            pass
                    return False
                time.sleep(0.04)
        finally:
            with _state_lock:
                if _current_process is process:
                    _current_process = None
        if process.returncode == 0 and not _is_cancelled(generation):
            return True
    print("Warning: no audio player found (install alsa-utils for aplay).")
    return False


def speak(text, output_path=None, play=True):
    """Speak text out loud with Piper.

    Args:
        text: Words to say (mood tags and markdown are stripped first).
        output_path: Optional path to keep the generated WAV file.
        play: Set False to only generate the file without playing it.

    Returns:
        Path to the generated WAV file, or None if text was empty/skipped.
    """
    text = clean_text_for_speech(text)
    if not text:
        return None
    # Never talk over an open microphone (server arecord or browser recorder).
    if stt.is_recording():
        return None

    generation = _current_generation()
    # Serialize playback so calls queue instead of overlapping; stop_speaking()
    # bumps the generation so waiting calls abort immediately.
    with _play_lock:
        if _is_cancelled(generation) or stt.is_recording():
            return None

        if output_path is not None:
            # Caller wants to keep the file.
            path = synthesize_to_wav(text, output_path)
            if play:
                play_wav(path, generation=generation)
            return path

        # No output path: use a temporary file, play it, then delete it so audio
        # files do not pile up on the SD card.
        temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        temp_path = temp.name
        temp.close()
        try:
            synthesize_to_wav(text, temp_path)
            if _is_cancelled(generation):
                return None
            if play:
                play_wav(temp_path, generation=generation)
        finally:
            # finally always runs, even if synthesis/playback failed.
            try:
                os.remove(temp_path)
            except OSError:
                pass
        return None


# ---- Simple Arduino-style named functions ----------------------------------
def Piper_start():
    """Load the Piper voice model into memory now instead of on first use.

    Call this once at the start of a voice script if you want the first
    sentence to be fast:

        import server
        server.Piper_start()

    Returns True when the voice is ready.
    """
    load_voice()
    return True


def Piper_speak(text, output_path=None, play=True):
    """Say text out loud with Piper.

    Example:
        server.Piper_speak("Hello, I am Knox.")
    """
    return speak(text, output_path=output_path, play=play)


def Piper_save(text, output_path="speech.wav"):
    """Save text as spoken audio in a WAV file without playing it.

    Returns the Path to the saved file.

    Example:
        server.Piper_save("Saved to a file", "Code/recordings/speech.wav")
    """
    return synthesize_to_wav(text, output_path)


def Piper_play(path):
    """Play an existing WAV file through the speakers."""
    return play_wav(path)


def Piper_stop():
    """Interrupt current speech and cancel queued speech (barge-in)."""
    return stop_speaking()


# Lowercase aliases for people who prefer Python snake_case names.
piper_start = Piper_start
piper_speak = Piper_speak
piper_save = Piper_save
piper_play = Piper_play
piper_stop = Piper_stop
