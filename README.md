# Aibot-pi

a rebuld of my old project ai bot based on a rassberry pi it has been built up from scratch for a pi 5


run these commands to get the dependancies

Chat with Knox, a local workshop companion, through a browser-based sci-fi interface.

## Run

```bash
.venv/bin/python Code/main.py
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
- `KNOX_VOICE` — Piper voice model path (default: `voices/glados/glados_piper_medium.onnx`)
- `KNOX_WHISPER_MODEL` — faster-whisper model (default: `base`)
- `KNOX_RECORD_DEVICE` — optional `arecord` microphone device

Example:

```bash
KNOX_HOST=0.0.0.0 .venv/bin/python Code/main.py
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

- `Code/main.py` — main entry point for the web app
- `Code/server.py` — all easy functions (chat, memories, mood, STT, TTS, run)
- `Code/knox/config.py` — environment settings, paths, and constants
- `Code/knox/mood.py` — persistent mood and sentiment updates
- `Code/knox/memory.py` — categorized memory storage, search, and classification
- `Code/knox/ollama.py` — Ollama chat streaming, decision model, and model warm-up
- `Code/knox/backend.py` — high-level backend functions used by all interfaces
- `Code/knox/tts.py` — Piper text-to-speech
- `Code/knox/stt.py` — Whisper speech-to-text
- `Code/knox/modules/` — auto-discovered plug-in modules and templates
- `Code/knox/html_server.py` — HTML/API web server
- `Code/static/` — sci-fi HTML/CSS/JS interface
- `Code/examples/` — example scripts using the library
- `DOCUMENTATION.md` — full Arduino-style library reference
- `Code/prompts/system_prompt.txt` — roleplay base prompt
- `Code/memories.json` — saved memories
- `Code/mood.json` — persistent Knox mood

## Using Knox as a library

All the easy functions live in `Code/server.py`. Use the named functions to see
which tool each one controls:

```python
import sys
sys.path.insert(0, "Code")
import server

server.Ollama_start()                           # start Ollama + load model
reply = server.Ollama_chat("Hello Knox")        # chat with Ollama
print(reply)
server.Piper_speak(reply)                       # Piper text-to-speech

path = server.Whisper_record(seconds=5)         # record microphone
text = server.Whisper_transcribe(path)          # Whisper speech-to-text
```

The named `Ollama_*`, `Whisper_*`, and `Piper_*` functions are the ones used in
the docs and examples. Short aliases still exist for compatibility. See
[`DOCUMENTATION.md`](DOCUMENTATION.md) for every function, setting, and example.

## Modules

Knox modules are plug-in files like Modulino modules: small, focused, and
auto-discovered. `Code/knox/modules/` contains starter templates:

- `_template.py` — generic module template
- `_template_piper_tts.py` — Piper text-to-speech using `knox.tts`
- `_template_whisper_stt.py` — Whisper speech-to-text using `knox.stt`
- `_template_camera.py` — camera starter

To add a module:

```bash
cp Code/knox/modules/_template_piper_tts.py Code/knox/modules/piper_tts.py
```

Edit `name`, `description`, and set `enabled = True`, then restart Knox with
`Code/main.py`. Module files starting with `_` are templates and are ignored by
the loader. Every module uses the same lifecycle:

- `setup(app)` — receives the Knox backend module
- `start()` — starts threads or opens hardware
- `stop()` — stops threads or releases hardware
- `status()` — returns module information

Modules can call `self.app.get_reply(...)` or
`self.app.stream_chat_response(...)` to talk to Knox.

## Voice dependencies

Install these once on the Raspberry Pi:

```bash
sudo apt update
sudo apt install -y git python3-venv python3-pip alsa-utils
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install piper-tts faster-whisper
```

STT uses `arecord` (recording) and TTS uses `aplay`, both from `alsa-utils`.
The default Piper voice is `voices/glados/glados_piper_medium.onnx`; change it
with the `KNOX_VOICE` environment variable.

## Voice chat

In the web interface:

- **MIC** records from the microphone with `Whisper_listen()` and sends the transcription.
- **VOICE: ON/OFF** speaks Knox's replies aloud with `Piper_speak()`.

From Python, use the named functions:

```python
server.Ollama_start()
server.Whisper_start()
server.Piper_start()

reply = server.Ollama_chat("Hello Knox")
server.Piper_speak(reply)

heard, reply = server.listen_and_reply("question.wav")
```

