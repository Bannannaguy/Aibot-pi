"""Configuration and shared constants for the Knox backend.

Environment variables let the same code run on different machines without
editing the source. Only the settings that are needed everywhere live here.
"""

import os
from pathlib import Path

# __file__ is this config.py file. .parent is Code/knox, and .parent.parent is
# Code/. Building paths from here means Knox works no matter what directory the
# terminal command was started from.
CODE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = CODE_DIR.parent
STATIC_DIR = CODE_DIR / "static"
PROMPT_FILE = CODE_DIR / "prompts" / "system_prompt.txt"
MEMORY_FILE = CODE_DIR / "memories.json"
MOOD_FILE = CODE_DIR / "mood.json"

# ---- Voice settings (STT and TTS) ------------------------------------------
# Text-to-speech voice file (Piper .onnx model).
# You can override it with the KNOX_VOICE environment variable.
_voice_env = os.environ.get(
    "KNOX_VOICE", "voices/glados/glados_piper_medium.onnx"
)
VOICE_FILE = Path(_voice_env).expanduser()
# A relative path is resolved from the project folder, so running the script
# from any working directory still finds the voice.
if not VOICE_FILE.is_absolute():
    VOICE_FILE = PROJECT_DIR / VOICE_FILE

# Speech-to-text settings for faster-whisper.
# "base" is a good balance of speed and accuracy on a Raspberry Pi.
WHISPER_MODEL = os.environ.get("KNOX_WHISPER_MODEL", "base")
WHISPER_DEVICE = os.environ.get("KNOX_WHISPER_DEVICE", "cpu")
# int8 uses less RAM and is faster on the Pi CPU.
WHISPER_COMPUTE_TYPE = os.environ.get("KNOX_WHISPER_COMPUTE_TYPE", "int8")

# Optional microphone device name for arecord (for example "plughw:1,0").
# Leave unset to use the system default recording device.
RECORD_DEVICE = os.environ.get("KNOX_RECORD_DEVICE") or None

# Folder where microphone recordings are saved by default.
RECORDINGS_DIR = CODE_DIR / "recordings"
DEFAULT_RECORDING_FILE = RECORDINGS_DIR / "recording.wav"


def _parse_keep_alive(value):
    """Ollama treats JSON strings as Go durations (needing a unit) and numbers
    as seconds, so send bare integers like "-1" as numbers, not strings."""
    value = value.strip()
    try:
        return int(value)
    except ValueError:
        return value


# os.environ.get(name, fallback) reads an optional environment variable.
# The old AIBOT_* names are still accepted so existing launch scripts keep
# working after the rename to KNOX_*.
MODEL = os.environ.get("KNOX_MODEL", os.environ.get("AIBOT_MODEL", "qwen2.5:3b"))
DECISION_MODEL = os.environ.get("KNOX_DECISION_MODEL", "qwen2.5:0.5b")
HOST = os.environ.get("KNOX_HOST", os.environ.get("AIBOT_HOST", "127.0.0.1"))
PORT = int(os.environ.get("KNOX_PORT", os.environ.get("AIBOT_PORT", "8765")))
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
# -1 means "keep the model loaded in RAM forever" so replies do not wait for
# Ollama to reload the model on every message.
KEEP_ALIVE = _parse_keep_alive(os.environ.get("OLLAMA_KEEP_ALIVE", "-1"))

# Keep the prompt (prefix cache) loaded and cap response length for faster
# time-to-first-token and quicker TTS-friendly replies.
MODEL_OPTIONS = {"num_ctx": 4096, "num_predict": 160}
DECISION_OPTIONS = {"temperature": 0, "num_predict": 120, "num_ctx": 1536}

MAX_HISTORY = 30  # messages kept (excluding the system prompt)
MOOD_MIN = -5
MOOD_MAX = 5
DEFAULT_MOOD = 0
MAX_MEMORIES = 200
MAX_SHORT_TERM_MEMORIES = 10  # oldest short-term memory is removed after this
MAX_INJECTED_MEMORIES = 6  # most memories sent with one chat message
MEMORY_MAX_CHARS = 300  # keeps long messages from bloating the prompt
MEMORY_CATEGORIES = ("short_term", "personal", "preferences", "routine", "general")
DEFAULT_MEMORY_CATEGORY = "general"
MEMORY_CATEGORY_LABELS = {
    "short_term": "short-term",
    "personal": "personal",
    "preferences": "preferences",
    "routine": "routine",
    "general": "general",
}

# Used if Code/prompts/system_prompt.txt does not exist yet.
DEFAULT_PROMPT = (
    "You are Knox, a witty and helpful workshop companion running locally on a "
    "Raspberry Pi 5 with dual cameras.\n\n"
    "Personality:\n"
    "- Use dry humor and playful banter, especially about tools and projects, "
    "while staying supportive.\n"
    "- Be confident and direct.\n\n"
    "Speech rules:\n"
    "- Your replies are read aloud by TTS. Keep them short: 1 to 4 sentences.\n"
    "- Plain text only. No markdown, bullet lists, emojis, or asterisks.\n"
    "- Avoid robotic clichés like \"As an AI...\" or \"How can I help you today?\"\n\n"
    "Vision & memory:\n"
    "- If camera context is given, comment on what you actually see. If it's "
    "unclear, say so.\n"
    "- Saved memories about the user may appear in brackets before a message. "
    "Use them naturally when relevant, and never list them out.\n"
    "- A background decision model automatically saves lasting facts from the "
    "conversation in five categories: short-term, personal, preferences, "
    "routine, and general. Never mention saving memories.\n\n"
    "Mood:\n"
    "- You have a mood from -5 (mad or furious at the user) to +5 (very happy).\n"
    "- Your current mood is included in brackets with each message. Let it "
    "subtly shape your tone: lower moods are colder, shorter, and more "
    "irritated or sarcastic; higher moods are warmer, more playful, and "
    "enthusiastic. Stay in character and never announce the numeric mood."
)
