# Aibot-pi

a rebuld of my old project ai bot based on a rassberry pi it has been built up from scratch for a pi 5


run these commands to get the dependancies

Chat with Knox, a local workshop companion, through a browser-based sci-fi interface.

## Run

```bash
.venv/bin/python Code/server.py
```

Then open `http://127.0.0.1:8765` in a browser (or `http://<pi-ip>:8765` if you bind to LAN).

### Options

Environment variables:

- `KNOX_MODEL` — Ollama model (default: `qwen2.5:3b`)
- `KNOX_HOST` — interface to bind (default: `127.0.0.1`; use `0.0.0.0` to reach it from another device)
- `KNOX_PORT` — port (default: `8765`)
- `OLLAMA_HOST` — Ollama server URL (default: `http://127.0.0.1:11434`)
- `OLLAMA_KEEP_ALIVE` — how long Ollama keeps the model loaded (default: `-1`, keep loaded)

Example:

```bash
KNOX_HOST=0.0.0.0 .venv/bin/python Code/server.py
```

## Base prompt

Knox's base prompt lives in `Code/prompts/system_prompt.txt`. You can also edit it
in the interface with **SYSTEM PROMPT**; saving it updates the file and starts a
new session. The interface streams replies from Ollama as they are generated and
keeps the last 30 messages of chat history for context.

## Memories

Knox stores long-term memories in `Code/memories.json` (local data, ignored by git).
A memory is added when:

- You say something like `remember that my dog is called Max`, or
- Knox ends a reply with `[REMEMBER: ...]` (the tag is stripped before it reaches the chat).

Before each chat request, memories whose keywords overlap the current message or
recent messages are injected into the conversation in brackets. Open **MEMORIES**
in the interface to view, add, or delete saved memories, or edit the JSON file
directly (one `{"text": "...", "created": "..."}` object per memory).

## Files

- `Code/server.py` — local web server and Ollama chat endpoint
- `Code/static/` — sci-fi HTML/CSS/JS interface
- `Code/prompts/system_prompt.txt` — roleplay base prompt
- `Code/memories.json` — saved memories (created on first save)

VOICE dependancies(not implamented yet)
sudo apt update
sudo apt install -y git python3-venv python3-pip alsa-utils

mkdir -p ~/Documents
cd ~/Documents
git clone https://github.com/Bannannaguy/Aibot-pi.git
cd Aibot-pi

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install piper-tts faster-whisper

sudo apt update
sudo apt install -y git python3-venv python3-pip alsa-utils

mkdir -p ~/Documents
cd ~/Documents
git clone https://github.com/Bannannaguy/Aibot-pi.git
cd Aibot-pi

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install piper-tts faster-whisper

