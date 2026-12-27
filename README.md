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
- `KNOX_DECISION_MODEL` — Ollama model used to auto-classify memories (default: `qwen2.5:0.5b`)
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

Knox stores long-term memories in `Code/memories.json`.
Memories are organized into five categories: `short_term`, `personal`,
`preferences`, `routine`, and `general`.

Clear memory facts (explicit `remember that ...` requests, personal details,
preferences, routines, current tasks, and greetings/small talk) are saved
immediately with keyword classification. Ambiguous messages are handled by the
decision model (`KNOX_DECISION_MODEL`, default `qwen2.5:0.5b`). Legacy
`[REMEMBER: ...]` tags are also supported.

Short-term memories keep a rolling maximum of **10** entries: when an 11th
short-term memory is added, the oldest short-term memory is deleted
automatically. Other categories are not affected.

Before each chat request, memories whose keywords overlap the current message or
recent messages are injected into the conversation in brackets with their
category. Open **MEMORIES** in the interface to view memories by category, add
memories manually (auto-classified or with a category override), or delete them.
You can also edit the JSON file directly (one
`{"text": "...", "category": "...", "created": "..."}` object per memory).

## Mood

Knox has a persistent mood from `-5` (mad at the user) to `+5` (happy), stored
in `Code/mood.json`. A fast sentiment check on each user message updates the
mood by `-2` to `+2` (insults lower it, thanks/praise raise it, neutral or task
messages leave it unchanged), then clamps it to `-5..+5` and saves it. The
current mood is shown as the **MOOD** chip in the interface and injected into
the next chat message so Knox's tone follows it. Starting a new session keeps
the mood; `POST /api/mood` with `{"mood": 0}` or `{"delta": 1}` can set or nudge
it manually.

## Files

- `Code/server.py` — local web server and Ollama chat endpoint
- `Code/static/` — sci-fi HTML/CSS/JS interface
- `Code/prompts/system_prompt.txt` — roleplay base prompt
- `Code/memories.json` — saved memories
- `Code/mood.json` — persistent Knox mood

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

