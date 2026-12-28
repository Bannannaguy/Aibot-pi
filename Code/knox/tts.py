"""Text-to-speech (TTS) using Piper.

TTS means "Text To Speech": it turns written words into spoken audio.
This module uses the Piper Python package and a voice model file (for example
`voices/glados/glados_piper_medium.onnx`) to create a WAV sound file, then
plays it with aplay (or paplay).

Easy functions in this file:
    Piper_start()                       -> load the Piper voice model
    Piper_speak("Hello")                -> create audio and play it out loud
    Piper_save(text, path)              -> save spoken audio to a .wav file
    Piper_play(path)                    -> play an existing .wav file

The voice model is loaded only the first time it is needed, because loading it
takes a moment and uses memory.
"""

import io
import os
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

from . import config

# Only one voice object should be created even if two threads ask at once.
_lock = threading.Lock()
_voice = None  # filled in by load_voice(), kept loaded for faster speech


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
    """Turn text into spoken audio and save it as a WAV file.

    Args:
        text: What to say.
        output_path: Where to save the .wav file (str or Path).

    Returns:
        Path to the saved WAV file, or None if text was empty.
    """
    text = str(text).strip()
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
    """Turn text into spoken audio and return the WAV bytes in memory.

    Useful if you want to send audio over a network or save it yourself.
    Returns b"" if text is empty.
    """
    text = str(text).strip()
    if not text:
        return b""

    voice = load_voice()
    # BytesIO is a file-like object that stores bytes in RAM instead of disk.
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)
    return buffer.getvalue()


def play_wav(path):
    """Play a WAV file through the speakers.

    Tries aplay (ALSA, common on Raspberry Pi), then paplay (PulseAudio).
    Returns True if a player command ran, False if no player was found.
    """
    path = str(path)
    # shutil.which() finds a command on PATH, or returns None if missing.
    for command in ("aplay", "paplay"):
        player = shutil.which(command)
        if not player:
            continue
        if command == "aplay":
            args = [player, "-q", path]  # -q = quiet (no extra text output)
        else:
            args = [player, path]
        try:
            result = subprocess.run(args, check=False)
            if result.returncode == 0:
                return True
        except OSError as exc:
            print(f"Warning: could not play audio with {command}: {exc}")
    print("Warning: no audio player found (install alsa-utils for aplay).")
    return False


def speak(text, output_path=None, play=True):
    """Speak text out loud with Piper.

    Args:
        text: Words to say.
        output_path: Optional path to keep the generated WAV file.
        play: Set False to only generate the file without playing it.

    Returns:
        Path to the generated WAV file, or None if text was empty.
    """
    text = str(text).strip()
    if not text:
        return None

    if output_path is not None:
        # Caller wants to keep the file.
        path = synthesize_to_wav(text, output_path)
        if play:
            play_wav(path)
        return path

    # No output path: use a temporary file, play it, then delete it so audio
    # files do not pile up on the SD card.
    # delete=False is needed because Windows/other tools cannot open an
    # already-open temp file by name; we delete it ourselves in finally.
    temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    temp_path = temp.name
    temp.close()
    try:
        synthesize_to_wav(text, temp_path)
        if play:
            play_wav(temp_path)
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


# Lowercase aliases for people who prefer Python snake_case names.
piper_start = Piper_start
piper_speak = Piper_speak
piper_save = Piper_save
piper_play = Piper_play
