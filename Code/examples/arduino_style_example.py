"""Arduino-style voice example.

This shows the named functions exactly as you would call them in a script:
    Ollama_start() / Ollama_chat() / Ollama_stop()
    Whisper_record() / Whisper_transcribe()
    Piper_speak()

Run:
    .venv/bin/python Code/examples/arduino_style_example.py
"""

import sys
from pathlib import Path

# Add Code/ so `import server` works from the examples folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


def main():
    # 1. Make sure Ollama is running and load its chat model.
    print("Starting Ollama...")
    if not server.Ollama_start():
        print("Ollama is not ready. Is it installed and running?")
        return

    # 2. Load the Piper voice.
    print("Loading Piper voice...")
    server.Piper_start()

    # 3. Record 5 seconds from the microphone into Code/recordings/recording.wav.
    print("Recording 5 seconds... speak now.")
    recording_path = server.Whisper_record(seconds=5)
    print("Saved recording:", recording_path)

    # 4. Turn the recording into text with Whisper.
    print("Transcribing with Whisper...")
    user_text = server.Whisper_transcribe(recording_path)
    print("You said:", user_text)
    if not user_text:
        print("No speech was recognized.")
        return

    # 5. Send the text to Knox (Ollama) and speak the reply with Piper.
    reply = server.Ollama_chat(user_text)
    print("Knox said:", reply)
    server.Piper_speak(reply)

    # 6. Optional: free model RAM when the script is finished.
    server.Ollama_stop()


if __name__ == "__main__":
    main()
