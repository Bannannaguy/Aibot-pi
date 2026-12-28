"""Ask Knox one question and print the reply.

Run:
    .venv/bin/python Code/examples/chat_example.py
"""

import sys
from pathlib import Path

# Add the Code/ folder so `import server` works from this examples folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402


def main():
    message = "Hello Knox! What are you working on today?"
    if len(sys.argv) > 1:
        # If arguments were given, use them as the message.
        message = " ".join(sys.argv[1:])

    print(f"You: {message}")
    server.Ollama_start()
    reply = server.Ollama_chat(message)
    print(f"Knox: {reply}")


if __name__ == "__main__":
    main()
