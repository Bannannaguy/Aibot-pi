# Aibot-pi

A port of my previous AI bot project to the Pi 5 for better performance.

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

## Voice (planned)

You will need to get Piper and faster-whisper. Instructions will be written when done with the project.
