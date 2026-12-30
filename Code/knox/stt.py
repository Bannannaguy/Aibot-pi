"""Speech-to-text (STT) using faster-whisper.

STT means "Speech To Text": it listens to audio and writes down the words.
Easy functions in this file:
    Whisper_start()                  -> load the Whisper model
    Whisper_record(path, seconds)    -> record from the microphone using arecord
    Whisper_transcribe(path)         -> turn an audio file into text
    Whisper_listen(path=None, secs)  -> record (optional) then transcribe

The Whisper model is loaded only the first time it is needed because it takes
a few seconds and uses RAM.
"""

import os
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

from . import config

# Protect model loading so two threads do not load two copies at once.
_lock = threading.Lock()
_model = None  # filled in by load_model(), kept loaded for faster recognition

# Tracks whether a microphone recording is active (server-side arecord or the
# browser's MediaRecorder, which reports its state through the API). TTS checks
# this so Knox does not talk over an open microphone.
_recording_lock = threading.Lock()
_recording = False


def is_recording():
    """Return True while a microphone recording is active."""
    with _recording_lock:
        return _recording


def set_recording(active):
    """Mark whether a microphone recording is active."""
    global _recording
    with _recording_lock:
        _recording = bool(active)


def load_model():
    """Load the faster-whisper model once and reuse it.

    Returns a WhisperModel. Raises RuntimeError with a helpful message if
    faster-whisper is not installed.
    """
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                try:
                    # The import is inside the function so importing Knox does
                    # not fail if faster-whisper is not installed yet.
                    from faster_whisper import WhisperModel
                except ImportError as exc:
                    raise RuntimeError(
                        "faster-whisper is not installed. Run: "
                        ".venv/bin/pip install faster-whisper"
                    ) from exc

                print(f"Loading Whisper model: {config.WHISPER_MODEL}")
                # First use may download the model into the Hugging Face cache.
                # device="cpu" is used because a Pi has no NVIDIA GPU.
                # compute_type="int8" uses less memory and is faster on CPU.
                _model = WhisperModel(
                    config.WHISPER_MODEL,
                    device=config.WHISPER_DEVICE,
                    compute_type=config.WHISPER_COMPUTE_TYPE,
                )
    return _model


def record_audio(output_path, seconds=5):
    """Record from the microphone into a WAV file using arecord.

    Args:
        output_path: Where to save the recording (str or Path).
        seconds: How many seconds to record.

    Returns:
        Path to the recorded WAV file.

    Whisper likes 16 kHz (16000 samples/sec), mono (1 channel), 16-bit audio.
    arecord is part of ALSA on Raspberry Pi OS.
    """
    arecord = shutil.which("arecord")
    if not arecord:
        raise RuntimeError(
            "arecord was not found. Install it with: sudo apt install alsa-utils"
        )

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Build the command as a list of separate arguments (safer than a shell
    # string because file names with spaces work correctly).
    command = [
        arecord,
        "-q",                 # quiet (no extra status text)
        "-f", "S16_LE",       # format: signed 16-bit little-endian
        "-r", "16000",        # sample rate: 16000 Hz
        "-c", "1",            # channels: mono
        "-d", str(int(seconds)),  # duration in seconds
    ]
    if config.RECORD_DEVICE:
        command.extend(["-D", config.RECORD_DEVICE])
    command.append(str(output_path))

    set_recording(True)
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    finally:
        set_recording(False)
    if result.returncode != 0:
        detail = (result.stderr or "").strip()
        raise RuntimeError(f"arecord failed: {detail or result.returncode}")
    return output_path


def _read_wav(audio_path):
    """Read a WAV file and return 16 kHz mono float audio as a numpy array.

    Whisper wants sound as numbers between -1 and +1 at 16000 samples per
    second. We read the WAV with Python's built-in `wave` module, convert the
    bytes to numbers with numpy, mix stereo down to mono, and resample if the
    file uses a different sample rate.
    """
    # Import numpy here so importing Knox does not need numpy until STT is used.
    import numpy as np

    with wave.open(str(audio_path), "rb") as wav:
        channels = wav.getnchannels()       # 1 = mono, 2 = stereo
        sample_width = wav.getsampwidth()   # bytes per sample (2 = 16-bit)
        sample_rate = wav.getframerate()    # samples per second, e.g. 22050
        raw = wav.readframes(wav.getnframes())

    # Convert raw bytes into numbers between -1.0 and +1.0.
    if sample_width == 2:
        # "<i2" means signed 16-bit little-endian integer.
        samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sample_width == 1:
        # 8-bit WAV is unsigned (0..255), so shift it to -128..127 first.
        samples = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sample_width == 4:
        samples = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise RuntimeError(
            f"Unsupported WAV sample width: {sample_width} bytes. "
            "Use 16-bit PCM audio (arecord default)."
        )

    # Stereo has left/right samples alternating. Average them into one channel.
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)

    # Resample to 16000 Hz if needed. np.interp stretches the waveform to the
    # new length, which is simple and fast enough for short voice clips.
    target_rate = 16000
    if sample_rate != target_rate and len(samples) > 0:
        new_length = int(round(len(samples) * target_rate / sample_rate))
        old_positions = np.linspace(0.0, 1.0, num=len(samples), endpoint=False)
        new_positions = np.linspace(0.0, 1.0, num=new_length, endpoint=False)
        samples = np.interp(new_positions, old_positions, samples).astype(np.float32)

    return samples


def _load_audio(audio_path):
    """Load any audio file as 16 kHz mono float audio for Whisper.

    WAV files are read directly. Other formats are converted to a temporary
    WAV using ffmpeg when it is installed.
    """
    audio_path = Path(audio_path)
    if audio_path.suffix.lower() == ".wav":
        return _read_wav(audio_path)

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            f"Unsupported audio format: {audio_path.suffix}. "
            "Use a WAV file or install ffmpeg."
        )

    temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    temp_path = temp.name
    temp.close()
    try:
        result = subprocess.run(
            [
                ffmpeg,
                "-y",              # overwrite the temp file if it exists
                "-i", str(audio_path),  # input file
                "-ar", "16000",    # output sample rate
                "-ac", "1",        # mono
                temp_path,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            detail = (result.stderr or "").strip()
            raise RuntimeError(f"ffmpeg could not convert audio: {detail}")
        return _read_wav(temp_path)
    finally:
        try:
            os.remove(temp_path)
        except OSError:
            pass


# Common Whisper hallucinations on silence or background noise. These are
# filtered out so a quiet room does not send "Thank you." to the chat model.
_HALLUCINATION_PHRASES = frozenset(
    {
        "thank you",
        "thanks",
        "thank you.",
        "thank you for watching",
        "thanks for watching",
        "thanks for watching!",
        "thank you for watching!",
        "thank you for your attention",
        "please subscribe",
        "subscribe",
        "like and subscribe",
        "you",
        "bye",
        "bye.",
        "goodbye",
        "music",
        "applause",
        "silence",
        "transcribed by",
        "subtitles by",
        "amara.org",
        "www.amara.org",
    }
)


def is_silent_audio(audio, threshold=0.0015, min_seconds=0.2):
    """Return True when loaded audio is effectively silent or too short."""
    try:
        import numpy as np
    except ImportError:  # pragma: no cover - numpy is a faster-whisper dependency
        return False
    if audio is None or len(audio) == 0:
        return True
    if len(audio) < int(16000 * min_seconds):
        return True
    rms = float(np.sqrt(np.mean(np.square(audio.astype(np.float32)))))
    return rms < threshold


def clean_transcript(text):
    """Normalize a transcript and drop common silence hallucinations."""
    text = " ".join(str(text or "").split()).strip()
    if not text:
        return ""
    # Remove bracketed non-speech markers such as [BLANK_AUDIO] or (music).
    cleaned = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", text)
    cleaned = " ".join(cleaned.split()).strip()
    if not cleaned:
        return ""
    lowered = cleaned.casefold().strip(" .,!?;:-\"'")
    if lowered in _HALLUCINATION_PHRASES:
        return ""
    # A single repeated word ("you you you") is also a common hallucination.
    words = lowered.split()
    if len(words) >= 2 and len(set(words)) == 1 and len(words) > 2:
        return ""
    # Very short non-word noise fragments are not useful chat input.
    if len(cleaned) <= 1:
        return ""
    return cleaned


def transcribe(audio_path):
    """Turn an audio file into text with Whisper.

    Applies Silero VAD (vad_filter=True), disables conditioning on previous
    text to avoid runaway loops, and filters silence/hallucinations.

    Args:
        audio_path: Path to a WAV/MP3/etc. audio file.

    Returns:
        The recognized text as one string (empty string if nothing was said).
    """
    audio_path = Path(audio_path)
    if not audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    # Prepare the sound as a numpy array so Whisper does not need its own
    # external audio decoder.
    audio = _load_audio(audio_path)
    # Do not even wake the model for an empty/silent clip.
    if is_silent_audio(audio):
        return ""

    model = load_model()
    # model.transcribe() returns two things:
    #   1. `segments`: a lazy iterator of pieces of speech
    #   2. `info`: details about the audio/language (we ignore it with `_`)
    segments, _info = model.transcribe(
        audio,
        vad_filter=True,
        condition_on_previous_text=False,
    )
    # Whisper only does work as we loop over the segments. Each segment has
    # `.text`, so we strip extra spaces and join all pieces with spaces.
    # Skip segments Whisper itself marks as likely non-speech.
    pieces = []
    for segment in segments:
        no_speech = getattr(segment, "no_speech_prob", 0.0) or 0.0
        if no_speech >= 0.85:
            continue
        piece = str(getattr(segment, "text", "")).strip()
        if piece:
            pieces.append(piece)
    return clean_transcript(" ".join(pieces))


def transcribe_bytes(data, suffix=".wav"):
    """Transcribe raw audio bytes (for browser microphone uploads)."""
    if not data:
        return ""
    temp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    temp_path = temp.name
    try:
        temp.write(data)
        temp.close()
        return transcribe(temp_path)
    finally:
        try:
            os.remove(temp_path)
        except OSError:
            pass


def listen(audio_path=None, seconds=5):
    """Get text from speech.

    If audio_path is given, transcribe that file.
    If audio_path is None, record from the microphone for `seconds` seconds
    and then transcribe the recording.
    """
    if audio_path is not None:
        return transcribe(audio_path)

    # Record to a temporary WAV file, then delete it after transcribing.
    temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    temp_path = temp.name
    temp.close()
    try:
        record_audio(temp_path, seconds=seconds)
        return transcribe(temp_path)
    finally:
        # Clean up the temp recording even if recording/transcribing failed.
        try:
            os.remove(temp_path)
        except OSError:
            pass


# ---- Simple Arduino-style named functions ----------------------------------
def Whisper_start():
    """Load the Whisper model into memory now instead of on first use.

    Call this once at the start of a voice script if you want the first
    transcription to be fast:

        import server
        server.Whisper_start()

    Returns True when the model is ready.
    """
    load_model()
    return True


def Whisper_record(output_path=None, seconds=5):
    """Record from the microphone into a WAV file.

    If output_path is omitted, the recording is saved to
    `Code/recordings/recording.wav` so you can find and reuse it later.

    Example:
        path = server.Whisper_record(seconds=5)
        text = server.Whisper_transcribe(path)
    """
    if output_path is None:
        output_path = config.DEFAULT_RECORDING_FILE
    return record_audio(output_path, seconds=seconds)


def Whisper_transcribe(audio_path):
    """Turn an audio file into text with Whisper.

    Example:
        text = server.Whisper_transcribe("Code/recordings/recording.wav")
    """
    return transcribe(audio_path)


def Whisper_listen(audio_path=None, seconds=5):
    """Record from the mic (or use a file) and return the text.

    Example:
        text = server.Whisper_listen(seconds=5)
    """
    return listen(audio_path=audio_path, seconds=seconds)


# Lowercase aliases for people who prefer Python snake_case names.
whisper_start = Whisper_start
whisper_record = Whisper_record
whisper_transcribe = Whisper_transcribe
whisper_listen = Whisper_listen
