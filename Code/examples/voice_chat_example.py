"""Full voice turn: audio file -> Whisper -> Ollama -> Piper.

Run:
    .venv/bin/python Code/examples/voice_chat_example.py path/to/question.wav
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


def main():
    if len(sys.argv) < 2:
        print(
            "Usage: .venv/bin/python Code/examples/voice_chat_example.py "
            "question.wav"
        )
        return

    audio_path = sys.argv[1]
    heard = server.Whisper_transcribe(audio_path)
    print("You said:", heard)
    if not heard:
        print("No speech was recognized.")
        return

    server.Ollama_start()
    reply = server.Ollama_chat(heard)
    print("Knox said:", reply)
    # Uncomment to hear the reply through the speakers:
    # server.Piper_speak(reply)


if __name__ == "__main__":
    main()
