"""Transcribe an audio file with Whisper.

Run:
    .venv/bin/python Code/examples/stt_example.py path/to/audio.wav
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


def main():
    if len(sys.argv) < 2:
        print("Usage: .venv/bin/python Code/examples/stt_example.py audio.wav")
        return

    audio_path = sys.argv[1]
    print("Transcribing:", audio_path)
    text = server.Whisper_transcribe(audio_path)
    print("Text:", text)


if __name__ == "__main__":
    main()
