"""Create a WAV file with Piper text-to-speech.

Run:
    .venv/bin/python Code/examples/tts_example.py
    .venv/bin/python Code/examples/tts_example.py "Hello from Knox"
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


def main():
    text = "Hello! This is Knox speaking with Piper text to speech."
    if len(sys.argv) > 1:
        text = " ".join(sys.argv[1:])

    output = Path(__file__).resolve().parent / "knox_tts_output.wav"
    print("Saving speech to:", output)
    # play=False means: make the file, but do not play it through speakers.
    server.Piper_speak(text, output_path=output, play=False)
    print("Done.")


if __name__ == "__main__":
    main()
