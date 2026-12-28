"""Knox: modular local AI assistant backend.

Modules:
    config       - environment settings, paths, and constants
    mood         - persistent mood state and sentiment helpers
    memory       - categorized memory storage and retrieval
    ollama       - Ollama chat and decision-model client
    backend      - high-level functions for chat, memory, mood, and prompt state
    tts          - text-to-speech with Piper
    stt          - speech-to-text with Whisper (faster-whisper)
    modules      - plug-in modules (cameras, Piper, Whisper, etc.)
    html_server  - HTML/API web server around the backend
"""

# Package version number (shown to humans; not used to control behavior).
__version__ = "1.0.0"

# __all__ lists the names exported when someone writes `from knox import *`.
__all__ = [
    "config",
    "mood",
    "memory",
    "ollama",
    "backend",
    "tts",
    "stt",
    "modules",
    "html_server",
]
