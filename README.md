# Aibot-pi

a rebuld of my old project ai bot based on a rassberry pi it has been built up from scratch for a pi 5


run these commands to get the dependancies

Roleplay chat with a browser-based sci-fi interface and a roleplay system prompt.

## Run

```bash
.venv/bin/python Code/server.py
```

Then open `http://127.0.0.1:8765` in a browser (or `http://<pi-ip>:8765` if you bind to LAN).

### Options

Environment variables:

- `AIBOT_MODEL` — Ollama model (default: `gemma3:4b`)
- `AIBOT_HOST` — interface to bind (default: `127.0.0.1`; use `0.0.0.0` to reach it from another device)
- `AIBOT_PORT` — port (default: `8765`)

Example:

```bash
AIBOT_HOST=0.0.0.0 .venv/bin/python Code/server.py
```

## Roleplay base

The roleplay prompt lives in `Code/prompts/system_prompt.txt`. You can also edit it
in the interface with **SYSTEM PROMPT**; saving it updates the file and starts a
new session. The interface streams replies from Ollama as they are generated and
keeps the last 30 messages of chat history for context.

## Files

- `Code/server.py` — local web server and Ollama chat endpoint
- `Code/static/` — sci-fi HTML/CSS/JS interface
- `Code/prompts/system_prompt.txt` — roleplay base prompt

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

