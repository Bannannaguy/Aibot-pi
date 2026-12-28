# Knox Library Documentation

Knox is a local AI assistant for a Raspberry Pi. You can run it as a web app,
or import it from your own Python scripts like an Arduino library.

All of the main functions live in **`Code/server.py`**. The named Arduino-style
functions say which tool they control:

- `Ollama_*` — chat and model control
- `Whisper_*` — speech-to-text
- `Piper_*` — text-to-speech

The examples below use those named functions.

---

## Quick Start

### Run the web interface

```bash
.venv/bin/python Code/main.py
# or
.venv/bin/python Code/server.py
```

Then open `http://127.0.0.1:8765` in a browser.

### Use Knox from Python

Add `Code/` to your import path, then `import server`.

```python
import sys
sys.path.insert(0, "Code")
import server

server.Ollama_start()                      # start Ollama + load chat model
reply = server.Ollama_chat("Hello Knox")   # talk to Ollama
print(reply)
server.Piper_speak(reply)                  # speak with Piper

path = server.Whisper_record(seconds=5)    # record microphone
text = server.Whisper_transcribe(path)     # speech to text with Whisper
```

### Named Functions (Quick List)

```python
# Ollama
server.Ollama_start()             # start Ollama if needed + load model
server.Ollama_chat("hello")       # send message, get full reply text
server.Ollama_stream("hello")     # yield reply pieces as they are written
server.Ollama_stop()              # unload models from RAM

# Whisper (speech-to-text)
server.Whisper_start()            # load Whisper model now
server.Whisper_record()           # record 5 seconds -> returns WAV path
server.Whisper_record(seconds=8)  # record 8 seconds
server.Whisper_transcribe(path)   # audio file -> text
server.Whisper_listen()           # record + transcribe in one call

# Piper (text-to-speech)
server.Piper_start()              # load Piper voice now
server.Piper_speak("hello")       # say it out loud
server.Piper_save("hello", "out.wav")  # save WAV without playing
server.Piper_play("out.wav")      # play an existing WAV
```

### Install optional voice packages

Text-to-speech uses **Piper**, and speech-to-text uses **faster-whisper**:

```bash
.venv/bin/pip install piper-tts faster-whisper
```

The microphone and speaker tools come from ALSA on Raspberry Pi OS:

```bash
sudo apt install alsa-utils
```

---

## Library Structure

```text
Code/
  main.py              <-- main program loop and web server startup
  server.py            <-- import this: all easy functions
  knox/
    config.py          <-- settings and file paths
    backend.py         <-- main app logic
    ollama.py          <-- talks to Ollama
    memory.py          <-- saved memories
    mood.py            <-- mood value
    tts.py             <-- Piper text-to-speech
    stt.py             <-- Whisper speech-to-text
    html_server.py     <-- web routes and static files
    modules/           <-- auto-loaded plug-in modules + templates
  examples/            <-- small example scripts
  static/              <-- web page files
```

You normally only need `server.py`. The files in `knox/` are the lower-level
parts that `server.py` uses.

---

## API Reference

### Setup

#### `server.initialize()`

Loads the saved system prompt, memories, and mood from disk. You usually do not
need to call this yourself because every function calls it automatically the
first time it is needed.

```python
summary = server.initialize()
print(summary)  # {"memories": 3, "mood": 0}
```

---

### Ollama (chat)

#### `server.Ollama_start(wait_seconds=15)`

Starts Ollama if it is not already running, waits for it to respond, and loads
the chat model into memory. Returns `True` when ready.

```python
if server.Ollama_start():
    print("Ollama is ready")
```

#### `server.Ollama_chat(message)`

Sends one message to Ollama and returns Knox's complete reply as a string.
Mood and memory updates happen automatically.

```python
reply = server.Ollama_chat("What are you working on today?")
print(reply)
```

#### `server.Ollama_stream(message)`

A generator that yields reply text pieces as Ollama writes them.

```python
for piece in server.Ollama_stream("Tell me a short joke"):
    print(piece, end="", flush=True)
```

#### `server.Ollama_stop()`

Unloads Knox's models from Ollama memory. Ollama itself keeps running.

```python
server.Ollama_stop()
```

#### `server.reset_chat()`

Clears conversation history. The system prompt, memories, and mood stay.

```python
server.reset_chat()
```

#### `server.get_history()`

Returns the current conversation as a list of role/content dictionaries:

```python
history = server.get_history()
# [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "..."}]
```

The web chat loop uses `server.Ollama_stream()`. Choice of model, host, and
keep-alive time is controlled by environment variables (see Configuration).

---

### Memories

Memories have five categories: `short_term`, `personal`, `preferences`,
`routine`, and `general`. Short-term memories keep the newest 10 entries.

#### `server.remember(text, category=None)`

Saves a memory. If `category` is omitted, Knox chooses one automatically.
Returns `True` if saved, or `False` if the text was empty or a duplicate.

```python
server.remember("My name is Tyler", "personal")
server.remember("I like espresso")          # auto-classified as preferences
```

#### `server.get_memories()`

Returns all saved memories as a list:

```python
for memory in server.get_memories():
    print(memory["category"], memory["text"])
```

#### `server.forget(text)`

Deletes the matching memory. Returns `True` if something was deleted.

```python
server.forget("I like espresso")
```

#### `server.find_memories(query, limit=6)`

Returns saved memories whose keywords match the query.

```python
matches = server.find_memories("espresso")
```

---

### Mood

Mood is a whole number from **-5** (mad) to **+5** (happy) and is saved in
`Code/mood.json`. Clear insults and praise change it automatically during
chat.

#### `server.get_mood()`

Returns the current mood number.

#### `server.set_mood(value)`

Sets mood to `value`, clamped to `-5..+5`, and saves it.

```python
server.set_mood(3)   # happy
```

#### `server.change_mood(delta)`

Nudges mood by `-2..+2` and saves it.

```python
server.change_mood(-1)
```

---

### System Prompt and State

#### `server.get_system_prompt()`

Returns the current system prompt text.

#### `server.set_system_prompt(text)`

Saves a new system prompt to `Code/prompts/system_prompt.txt` and starts a fresh
conversation.

```python
server.set_system_prompt("You are Knox, a helpful workshop companion.")
```

#### `server.get_state()`

Returns the same data the web page uses: model names, prompt, history, mood,
and pending memory jobs.

---

### Piper (text-to-speech)

#### `server.Piper_start()`

Loads the Piper voice model now instead of on first use. Returns `True` when
ready.

```python
server.Piper_start()
```

#### `server.Piper_speak(text, output_path=None, play=True)`

Speaks text out loud using Piper.

- `output_path` — optional `.wav` path to keep the audio file
- `play=False` — create the WAV file without playing it

```python
server.Piper_speak("Hello, I am Knox.")

# Save a file instead of playing it:
server.Piper_speak("Testing one two three", "test.wav", play=False)
```

Returns the WAV path if `output_path` was given, otherwise `None`.

#### `server.Piper_save(text, output_path="speech.wav")`

Creates a WAV file from text without playing it.

```python
server.Piper_save("Saved audio", "output.wav")
```

#### `server.Piper_play(path)`

Plays an existing WAV file with `aplay` or `paplay`.

```python
server.Piper_play("output.wav")
```

---

### Whisper (speech-to-text)

#### `server.Whisper_start()`

Loads the Whisper model now instead of on first use. Returns `True` when ready.

```python
server.Whisper_start()
```

#### `server.Whisper_record(output_path=None, seconds=5)`

Records from the microphone into a 16 kHz mono WAV file using `arecord`.

With no `output_path`, it saves to `Code/recordings/recording.wav` and returns
the path.

```python
path = server.Whisper_record(seconds=8)
```

#### `server.Whisper_transcribe(audio_path)`

Transcribes an existing audio file to text using faster-whisper.

```python
text = server.Whisper_transcribe("voice_note.wav")
print(text)
```

WAV files are read directly. Other formats are converted with `ffmpeg` if it is
installed.

#### `server.Whisper_listen(audio_path=None, seconds=5)`

Records from the microphone (or uses the given audio file) and returns the
recognized text.

```python
text = server.Whisper_listen("question.wav")
text = server.Whisper_listen()             # record 5 seconds from the mic
text = server.Whisper_listen(seconds=8)    # record 8 seconds
```

---

### Voice chat

#### `server.listen_and_reply(audio_path=None, seconds=5, talk_back=True)`

Full voice turn: transcribe speech, ask Knox with `Ollama_chat()`, optionally
speak the reply with `Piper_speak()`, and return `(user_text, reply_text)`.

```python
heard, reply = server.listen_and_reply("question.wav", talk_back=False)
print("You said:", heard)
print("Knox said:", reply)
```

In the **web interface**:

- Click **MIC** to record from the microphone and send the transcription.
- Toggle **VOICE: ON/OFF** to speak Knox's replies out loud.
- The endpoints behind these buttons are `POST /api/voice/listen` and
  `POST /api/voice/speak`.

---

### Modules

#### `server.Modules_start()`

Discovers `Code/knox/modules/*.py`, calls `setup(backend)` and `start()` on
every enabled module, and returns their status list.

#### `server.Modules_stop()`

Calls `stop()` on every started module.

#### `server.Modules_list()`

Returns status dictionaries for all discovered modules.

---

### Web Server

#### `server.Server_start()`

Prepares Knox for the web interface: loads saved state with `initialize()`,
creates the HTTP server, and prints the startup banner. Returns the web server
object.

#### `server.Server_serve(web_server)`

Runs the main web request loop until interrupted.

#### `server.Server_stop(web_server)`

Closes the web server.

#### `Code/main.py` — main program loop

```python
web_server = server.Server_start()
server.Ollama_start()
server.Modules_start()
try:
    server.Server_serve(web_server)
except KeyboardInterrupt:
    print("\nShutting down.")
    server.Modules_stop()
    server.Server_stop(web_server)
```

`Code/main.py` uses only these Arduino-style `server.py` functions.

#### `server.run()`

Starts `Code/main.py` from Python. This is what `Code/server.py` calls when
executed.

---

## Configuration

Set environment variables before starting Knox:

| Variable | Default | What it does |
| --- | --- | --- |
| `KNOX_MODEL` | `qwen2.5:3b` | Main Ollama chat model |
| `KNOX_DECISION_MODEL` | `qwen2.5:0.5b` | Small model for ambiguous memories |
| `KNOX_HOST` | `127.0.0.1` | Web server address (`0.0.0.0` for LAN) |
| `KNOX_PORT` | `8765` | Web server port |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server URL |
| `OLLAMA_KEEP_ALIVE` | `-1` | Keep model loaded in RAM |
| `KNOX_VOICE` | `voices/glados/glados_piper_medium.onnx` | Piper voice file |
| `KNOX_WHISPER_MODEL` | `base` | faster-whisper model size/name |
| `KNOX_WHISPER_DEVICE` | `cpu` | Whisper device |
| `KNOX_WHISPER_COMPUTE_TYPE` | `int8` | Whisper speed/memory mode |
| `KNOX_RECORD_DEVICE` | system default | `arecord` microphone device |

Example:

```bash
KNOX_HOST=0.0.0.0 KNOX_WHISPER_MODEL=tiny.en .venv/bin/python Code/main.py
```

---

## Modules (Plug-ins)

Knox modules are auto-discovered from `Code/knox/modules/`. They are like
Modulino modules: small files with the same lifecycle.

Files starting with `_` (for example `_template.py`) are templates and are
ignored. To create a real module:

```bash
cp Code/knox/modules/_template.py Code/knox/modules/my_module.py
```

Edit the new file, set `enabled = True`, and restart Knox. A module looks like:

```python
from .base import KnoxModule

class MyModule(KnoxModule):
    name = "my_module"
    description = "What this module does."
    enabled = True

    def setup(self, app):
        self.app = app          # app is the Knox backend

    def start(self):
        self.started = True     # start threads/hardware here

    def stop(self):
        self.started = False    # stop threads/release hardware here

MODULE = MyModule()
```

Available templates:

- `_template.py` — generic module
- `_template_piper_tts.py` — speaks replies using `knox.tts`
- `_template_whisper_stt.py` — hears audio using `knox.stt`
- `_template_camera.py` — camera starter

Modules can call `self.app.get_reply(text)` or
`self.app.stream_chat_response(text)` to talk to Knox.

---

## Examples

Ready-to-run scripts live in `Code/examples/`:

- `chat_example.py` — send one message with `Ollama_chat()`
- `arduino_style_example.py` — uses `Ollama_start()`, `Whisper_record()`,
  `Whisper_transcribe()`, `Ollama_chat()`, `Piper_speak()`, and `Ollama_stop()`
- `tts_example.py` — save spoken audio with `Piper_speak(..., play=False)`
- `stt_example.py` — transcribe a WAV file with `Whisper_transcribe()`
- `voice_chat_example.py` — audio input -> `Whisper_transcribe()` ->
  `Ollama_chat()` -> `Piper_speak()`

Run one from the project folder:

```bash
.venv/bin/python Code/examples/chat_example.py
.venv/bin/python Code/examples/stt_example.py recording.wav
.venv/bin/python Code/examples/arduino_style_example.py
```

---

## Troubleshooting

**Piper voice file not found**  
Set `KNOX_VOICE` to the full path of your `.onnx` voice file, or put it at
`voices/glados/glados_piper_medium.onnx`.

**`arecord` or `aplay` not found**  
Install ALSA tools:

```bash
sudo apt install alsa-utils
```

**No microphone capture device**  
Check `arecord -l`. If the mic is not the default device, set
`KNOX_RECORD_DEVICE` (for example `plughw:1,0`).

**Whisper first run is slow**  
The first transcription downloads the Whisper model. After that it is cached.
For a faster/smaller model use:

```bash
KNOX_WHISPER_MODEL=tiny.en .venv/bin/python Code/examples/stt_example.py
```

**Ollama connection error**  
Make sure Ollama is running and the model is pulled:

```bash
ollama serve
ollama pull qwen2.5:3b
ollama pull qwen2.5:0.5b
```
