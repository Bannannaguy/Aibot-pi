# Aibot-pi — Knox v1.2.5

Knox is a local AI workshop companion built from scratch for a Raspberry Pi 5.
It chats through a browser-based sci-fi interface, keeps categorized memories
and a persistent mood, and can listen and talk using local speech models.
Everything runs on your own hardware through Ollama, faster-whisper, and Piper.

## Features

- **Local chat** with Ollama, streaming replies as they are generated with
  model thinking disabled where supported
- **Sci-fi web interface** with mood indicator, voice controls, and memory viewer
- **Automatic memories** across 20 categories with a rolling 10-entry short-term store, a 200-entry safety cap, consistent third-person normalization, and fuzzy/synonym-aware recall
- **Persistent mood** from `-5` (mad) to `+5` (happy) that shapes Knox's tone, with a background decision-model fallback when keyword sentiment finds nothing
- **Voice input** with browser `MediaRecorder`, browser VAD auto-stop, a live level meter, Cancel/Esc cancellation, and Whisper speech-to-text with Silero VAD and hallucination filtering
- **Voice output** with Piper text-to-speech, markdown/mood-tag cleanup, VOICE toggle, and barge-in interruption
- **Spontaneous blurts** from an idle background loop with a `BLURT` toggle and immediate double-click trigger
- **RAM-only camera** with live preview, snapshots, explicit disk saves, and age/count auto-cleanup
- **Editable system prompt** stored in a plain text file
- **Plug-in modules** with automatic discovery or an optional explicit import/lifecycle mode
- **Arduino-style Python library** in `Code/server.py` with full reference docs

## Requirements

- Raspberry Pi 5 with python 3
- [Ollama](https://ollama.com/) with the chat and decision models pulled:

```bash
ollama pull gemma4:e2b
ollama pull qwen2.5:0.5b
```

- A Piper voice model at `voices/glados/glados_piper_medium.onnx`
  (or set `KNOX_VOICE` to another `.onnx` file)
- Audio playback via `pw-play` (PipeWire, recommended for Bluetooth speakers), `paplay` (PulseAudio), or `aplay` (`alsa-utils`), plus `ffmpeg` for browser WebM/Opus recordings
- Browser microphone support (`MediaRecorder`) with microphone permission granted
- For the camera: `picamera2` (Raspberry Pi camera) or `opencv-python` (USB camera)

## Install

```bash
sudo apt update
sudo apt install -y git python3-venv python3-pip alsa-utils ffmpeg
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
| `KNOX_MODEL` | `gemma4:e2b` | Ollama chat model |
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
| `KNOX_BLURT_INTERVAL` | `180` | Seconds between spontaneous blurts |
| `KNOX_BLURT_ENABLED` | `1` | Start with spontaneous blurts on/off |
| `KNOX_CAMERA_INDEX` | `0` | OpenCV camera device index |
| `KNOX_CAMERA_BACKEND` | auto | `picamera2` or `opencv` (auto tries picamera2 first) |
| `KNOX_CAMERA_MAX_AGE_DAYS` | `7` | Delete saved captures older than this |
| `KNOX_CAMERA_MAX_FILES` | `50` | Maximum saved captures kept |
| `KNOX_CAMERA_JPEG_QUALITY` | `85` | JPEG capture quality (1-100) |
| `KNOX_EXPLICIT_MODULES` | `0` | Use explicit module imports instead of auto-discovery |
| `KNOX_MODULES` | empty | Comma-separated module file stems for explicit mode |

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
- **MIC** records with the browser's `MediaRecorder`, shows a live level meter
  and timer, uploads to `POST /api/voice/transcribe`, and sends the transcription.
  **VAD: ON/OFF** toggles browser voice activity detection, which uses an adaptive
  noise floor, auto-stops after about 1.1 seconds of silence once you speak, and
  cancels if no speech is detected within 8 seconds. **CANCEL** or **Esc** aborts
  a recording.
- **VOICE: ON/OFF** turns spoken replies on or off. Sending a new message or
  starting the mic interrupts current/queued Piper speech (barge-in), and TTS
  is skipped while the microphone is recording.
- **BLURT: ON/OFF** toggles spontaneous blurts; double-click it for an immediate
  blurt. Blurts appear as dismissible notifications and never change chat
  history, mood, or memories.
- **CAMERA** opens a RAM-only live preview with snapshot and explicit save.
- **MOOD** shows the current mood score and label.

## Memories

Knox stores long-term memories in `Code/memories.json` across 20 categories:
`short_term`, `personal`, `preferences`, `routine`, `projects`, `work`,
`education`, `family`, `relationships`, `pets`, `health`, `location`, `hobbies`,
`goals`, `skills`, `technology`, `devices`, `possessions`, `important_dates`, and
`general`.

Memories are normalized to a consistent third-person assistant perspective
(for example `I like tea` becomes `User likes tea`). Clear facts are classified
with weighted keyword evidence; when evidence is unclear the decision model is
asked, and if that fails the memory falls back to `general`. Legacy
`[REMEMBER: ...]` tags are also supported.

Short-term memory keeps a rolling maximum of **10** entries; adding an 11th
removes the oldest short-term memory. The whole store is capped at **200**
entries. Before each chat request, memories are recalled using exact keywords,
synonyms, and fuzzy typo matching, then injected with their category (up to 6
memories).

## Mood

Knox has a persistent mood from `-5` (mad at the user) to `+5` (happy), stored
in `Code/mood.json`. A fast sentiment check updates the mood by `-2` to `+2`
on each user message, clamps it to `-5..+5`, and saves it. When keyword
sentiment finds nothing, the local decision model checks the message in the
background while the UI keeps polling for the updated mood. The current mood is
shown in the interface and included in the next chat request so Knox's tone
follows it. Starting a new session keeps the mood. You can also set or nudge it
manually with `POST /api/mood` using `{"mood": 0}` or `{"delta": 1}`.

## Voice

- **Speech-to-text** uses faster-whisper with `vad_filter=True` (Silero VAD)
  and `condition_on_previous_text=False`. The browser records with
  `MediaRecorder`, runs its own adaptive VAD (toggle with **VAD: ON/OFF**),
  shows a live level meter, and uploads to `POST /api/voice/transcribe`.
  Non-WAV audio is converted with `ffmpeg` when available. Silent clips and
  common Whisper hallucinations are filtered out. The first run downloads the
  Whisper model.
- **Text-to-speech** uses Piper with the configured voice file, strips mood tags
  and markdown before synthesis, starts speaking complete sentences while the
  chat response is still streaming, and plays audio through `pw-play` (PipeWire
  default sink, including connected Bluetooth speakers), `paplay`, or
  `aplay`. `POST /api/voice/stop` (or `Piper_stop()`) interrupts current and
  queued speech, and TTS is skipped while a microphone recording is active.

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

## Spontaneous blurts

A background idle loop waits about `KNOX_BLURT_INTERVAL` seconds (180 by
default) and asks the local model for one short unprompted thought. Blurts are
queued for `GET /api/blurts` and shown as non-intrusive notifications without
writing chat history, mood, or memories. Toggle them with `BLURT: ON/OFF`
(`POST /api/blurt` with `{"action": "toggle"}`), or double-click for an
immediate blurt (`{"action": "trigger"}`).

## Camera

`Code/knox/camera.py` captures JPEG frames into memory as base64 by default;
nothing touches the disk. The browser preview polls `GET /api/camera/snapshot`
for live frames and can freeze a snapshot. Only an explicit
`POST /api/camera/save` or `Camera_save()` writes a file to `Code/captures/`,
then removes files older than `KNOX_CAMERA_MAX_AGE_DAYS` or beyond
`KNOX_CAMERA_MAX_FILES`. It supports `picamera2` and OpenCV and reports a clear
error when neither camera driver is available.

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
discovered and started automatically by default. For explicit control, set
`KNOX_EXPLICIT_MODULES=1` and list module file stems in `KNOX_MODULES` (for
example `KNOX_MODULES=piper_tts,camera`). Explicit mode imports only those
modules and starts/stops each through `Module_start()` / `Module_stop()`.
Starter templates are included:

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
    memory.py          categorized memory storage and fuzzy/synonym search
    mood.py            persistent mood and sentiment updates
    tts.py             Piper text-to-speech, cleanup, and barge-in
    stt.py             Whisper speech-to-text and filtering
    blurt.py           spontaneous background blurts
    camera.py          RAM-only camera capture and explicit saves
    html_server.py     web routes and static file server
    modules/           auto-discovered plug-in modules and templates
  static/              sci-fi HTML/CSS/JS interface
  examples/            runnable example scripts
  prompts/system_prompt.txt
  memories.json
  mood.json
  captures/            explicitly saved camera snapshots (ignored by git)
DOCUMENTATION.md       full library reference
voices/                local Piper voice models (not committed)
```

## API endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/state` | Model names, prompt, history, mood, pending updates |
| `GET` | `/api/mood` | Current mood and label |
| `GET` | `/api/memories` | Saved memories and category list |
| `GET` | `/api/blurts` | Poll/clear queued spontaneous blurts and enabled state |
| `GET` | `/api/camera/snapshot` | One RAM-only base64 JPEG frame |
| `POST` | `/api/chat` | Stream a chat reply as newline-separated JSON |
| `POST` | `/api/mood` | Set mood or adjust by `delta` |
| `POST` | `/api/reset` | Clear conversation history |
| `POST` | `/api/prompt` | Save a new system prompt |
| `POST` | `/api/memories` | Add a memory |
| `POST` | `/api/memories/delete` | Delete a memory |
| `POST` | `/api/blurt` | Toggle blurts or trigger one immediately |
| `POST` | `/api/camera/snapshot` | Same as GET snapshot |
| `POST` | `/api/camera/save` | Explicitly save a capture with auto-cleanup |
| `POST` | `/api/voice/listen` | Legacy server-side `arecord` + Whisper |
| `POST` | `/api/voice/transcribe` | Transcribe uploaded browser audio |
| `POST` | `/api/voice/recording` | Report browser mic recording state (skips TTS) |
| `POST` | `/api/voice/speak` | Speak text aloud with Piper |
| `POST` | `/api/voice/stop` | Barge-in: stop current/queued speech |

## Examples

```bash
sudo apt update
sudo apt install -y git python3-venv python3-pip alsa-utils ffmpeg
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install piper-tts faster-whisper
```

STT uses the browser's `MediaRecorder` (or legacy `arecord` from `alsa-utils`),
and TTS prefers `pw-play` (PipeWire, including Bluetooth speakers), then
`paplay`, then `aplay`. Install `ffmpeg` if your browser records WebM/Opus
audio.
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

