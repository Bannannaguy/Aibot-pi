# Aibot-pi — Knox v1.0.5

Knox is a local AI workshop companion built from scratch for a Raspberry Pi 5.
It chats through a browser-based sci-fi interface, keeps categorized memories
and a persistent mood, and can listen and talk using local speech models.
Everything runs on your own hardware through Ollama, faster-whisper, and Piper.

## Features

- **Local chat** with Ollama, streaming replies as they are generated
- **Sci-fi web interface** with mood indicator, voice controls, and memory viewer
- **Automatic memories** in five categories with a rolling 10-entry short-term store
- **Persistent mood** from `-5` (mad) to `+5` (happy) that shapes Knox's tone
- **Voice input** with Whisper speech-to-text and a microphone button
- **Voice output** with Piper text-to-speech and a VOICE toggle
- **Editable system prompt** stored in a plain text file
- **Plug-in modules** that are discovered and started automatically
- **Arduino-style Python library** in `Code/server.py` with full reference docs

## Requirements

- Raspberry Pi 5 with python 3
- [Ollama](https://ollama.com/) with the chat and decision models pulled:

```bash
ollama pull qwen2.5:3b
ollama pull qwen2.5:0.5b
```

- A Piper voice model at `voices/glados/glados_piper_medium.onnx`
  (or set `KNOX_VOICE` to another `.onnx` file)
- ALSA tools for the microphone and speakers

## Install

```bash
sudo apt update
sudo apt install -y git python3-venv python3-pip alsa-utils
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install piper-tts faster-whisper
```

## Run

```bash
.venv/bin/python Code/main.py
```

Open `http://127.0.0.1:8765` in a browser (or `http://<pi-ip>:8765` if bound
to the LAN). To use the simple terminal chat loop instead of the web interface:

```bash
.venv/bin/python Code/main.py --chat
```

`Code/server.py` also starts the web interface when run directly:

```bash
.venv/bin/python Code/server.py
```

## Configuration

Set environment variables before starting Knox:

| Variable | Default | Description |
| --- | --- | --- |
| `KNOX_MODEL` | `qwen2.5:3b` | Ollama chat model |
| `KNOX_DECISION_MODEL` | `qwen2.5:0.5b` | Model used to classify ambiguous memories |
| `KNOX_HOST` | `127.0.0.1` | Web server address (`0.0.0.0` for LAN access) |
| `KNOX_PORT` | `8765` | Web server port |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server URL |
| `OLLAMA_KEEP_ALIVE` | `-1` | How long Ollama keeps models loaded (`-1` = forever) |
| `KNOX_VOICE` | `voices/glados/glados_piper_medium.onnx` | Piper voice model |
| `KNOX_WHISPER_MODEL` | `base` | faster-whisper model size or name |
| `KNOX_WHISPER_DEVICE` | `cpu` | Whisper device |
| `KNOX_WHISPER_COMPUTE_TYPE` | `int8` | Whisper speed/memory mode |
| `KNOX_RECORD_DEVICE` | system default | Optional `arecord` microphone device |

Legacy `AIBOT_MODEL`, `AIBOT_HOST`, and `AIBOT_PORT` variables are still
accepted.

Example:

```bash
KNOX_HOST=0.0.0.0 KNOX_WHISPER_MODEL=tiny.en .venv/bin/python Code/main.py
```

## Web interface

- **TRANSMIT** sends a message and streams Knox's reply.
- **NEW SESSION** clears the chat history; memories, mood, and prompt stay.
- **MEMORIES** opens categorized memories where you can filter, add (with
  auto-classification or a category override), or delete entries.
- **SYSTEM PROMPT** edits `Code/prompts/system_prompt.txt`; saving starts a new
  session.
- **MIC** records from the microphone, transcribes with Whisper, and sends the
  text.
- **VOICE: ON/OFF** turns spoken replies on or off.
- **MOOD** shows the current mood score and label.

## Memories

Knox stores long-term memories in `Code/memories.json` across five categories:
`short_term`, `personal`, `preferences`, `routine`, and `general`.

Clear facts (explicit `remember that ...` requests, personal details,
preferences, routines, tasks, and greetings) are saved immediately with keyword
classification. Ambiguous messages are reviewed by the decision model. Legacy
`[REMEMBER: ...]` tags are also supported.

Short-term memory keeps a rolling maximum of **10** entries; adding an 11th
removes the oldest short-term memory. Before each chat request, memories whose
keywords overlap the current or recent messages are injected into the prompt
with their category (up to 6 memories).

## Mood

Knox has a persistent mood from `-5` (mad at the user) to `+5` (happy), stored
in `Code/mood.json`. A fast sentiment check updates the mood by `-2` to `+2`
on each user message, clamps it to `-5..+5`, and saves it. The current mood is
shown in the interface and included in the next chat request so Knox's tone
follows it. Starting a new session keeps the mood. You can also set or nudge it
manually with `POST /api/mood` using `{"mood": 0}` or `{"delta": 1}`.

## Voice

- **Speech-to-text** uses faster-whisper. Microphone recordings use `arecord`
  at 16 kHz mono, and non-WAV files are converted with `ffmpeg` when it is
  installed. The first run downloads the Whisper model.
- **Text-to-speech** uses Piper with the configured voice file and plays audio
  through `aplay` or `paplay`.

From the web interface, use **MIC** and **VOICE**. From Python:

```python
server.Ollama_start()
server.Piper_start()
server.Whisper_start()

reply = server.Ollama_chat("Hello Knox")
server.Piper_speak(reply)

path = server.Whisper_record(seconds=5)
text = server.Whisper_transcribe(path)

heard, reply = server.listen_and_reply("question.wav")
```

## Using Knox as a library

All easy functions live in `Code/server.py`:

```python
import sys
sys.path.insert(0, "Code")
import server

server.Ollama_start()
reply = server.Ollama_chat("Hello Knox")
print(reply)
server.Piper_speak(reply)

path = server.Whisper_record(seconds=5)
text = server.Whisper_transcribe(path)
```

The named `Ollama_*`, `Whisper_*`, and `Piper_*` functions are the ones used
throughout `DOCUMENTATION.md` and the example scripts. Short aliases still work
for compatibility. See [`DOCUMENTATION.md`](DOCUMENTATION.md) for every
function, setting, and example.

## Modules

Modules are small, focused plug-in files in `Code/knox/modules/` that are
discovered and started automatically. Starter templates are included:

- `_template.py` — generic module
- `_template_piper_tts.py` — Piper text-to-speech module
- `_template_whisper_stt.py` — Whisper speech-to-text module
- `_template_camera.py` — camera starter

To create one, copy a template, remove the leading underscore, edit `name`,
`description`, and set `enabled = True`, then restart Knox:

```bash
cp Code/knox/modules/_template_piper_tts.py Code/knox/modules/piper_tts.py
```

Files starting with `_` are ignored by the loader. Every module uses the same
lifecycle: `setup(app)`, `start()`, `stop()`, and `status()`. Modules can call
`self.app.get_reply(...)` or `self.app.stream_chat_response(...)` to talk to
Knox.

## Project structure

```text
Code/
  main.py              main entry point and terminal chat loop
  server.py            import this: all easy named functions
  knox/
    config.py          environment settings, paths, and constants
    backend.py         high-level backend logic
    ollama.py          Ollama chat, streaming, and decision model
    memory.py          categorized memory storage and search
    mood.py            persistent mood and sentiment updates
    tts.py             Piper text-to-speech
    stt.py             Whisper speech-to-text
    html_server.py     web routes and static file server
    modules/           auto-discovered plug-in modules and templates
  static/              sci-fi HTML/CSS/JS interface
  examples/            runnable example scripts
  prompts/system_prompt.txt
  memories.json
  mood.json
DOCUMENTATION.md       full library reference
voices/                local Piper voice models (not committed)
```

## API endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/state` | Model names, prompt, history, mood, pending updates |
| `GET` | `/api/mood` | Current mood and label |
| `GET` | `/api/memories` | Saved memories and category list |
| `POST` | `/api/chat` | Stream a chat reply as newline-separated JSON |
| `POST` | `/api/mood` | Set mood or adjust by `delta` |
| `POST` | `/api/reset` | Clear conversation history |
| `POST` | `/api/prompt` | Save a new system prompt |
| `POST` | `/api/memories` | Add a memory |
| `POST` | `/api/memories/delete` | Delete a memory |
| `POST` | `/api/voice/listen` | Record and transcribe with Whisper |
| `POST` | `/api/voice/speak` | Speak text aloud with Piper |

## Examples

```bash
.venv/bin/python Code/examples/chat_example.py
.venv/bin/python Code/examples/tts_example.py
.venv/bin/python Code/examples/stt_example.py recording.wav
.venv/bin/python Code/examples/voice_chat_example.py question.wav
.venv/bin/python Code/examples/arduino_style_example.py
```

## Troubleshooting

- **Ollama connection error** — make sure `ollama serve` is running and the
  models are pulled.
- **Piper voice file not found** — place the voice at
  `voices/glados/glados_piper_medium.onnx` or set `KNOX_VOICE`.
- **`arecord` or `aplay` not found** — install ALSA tools with
  `sudo apt install alsa-utils`.
- **Microphone not detected** — check `arecord -l` and set
  `KNOX_RECORD_DEVICE` (for example `plughw:1,0`).
- **First Whisper transcription is slow** — the model is downloaded on first
  use and cached; use `KNOX_WHISPER_MODEL=tiny.en` for a smaller model.

