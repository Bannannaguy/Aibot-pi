"""Template for a Whisper speech-to-text module.

Copy this file to `whisper_stt.py` and set `enabled = True` to let `main.py`
start it automatically. It uses the shared STT code in `Code/knox/stt.py`, so
you do not need to repeat the Whisper setup here.
"""

from .. import stt
from .base import KnoxModule


class WhisperSTTModule(KnoxModule):
    name = "whisper_stt"
    description = "Transcribes recorded audio with faster-whisper."
    version = "0.1.0"
    enabled = False  # change to True to auto-start this module

    def setup(self, app):
        # `app` is the Knox backend; keep it so transcribe_and_reply() can use it.
        self.app = app

    def transcribe(self, audio_path):
        # Convert an audio file into text using Code/knox/stt.py.
        return stt.transcribe(audio_path)

    def transcribe_and_reply(self, audio_path):
        # Hear audio -> get Knox's reply -> return both texts.
        user_text = self.transcribe(audio_path)
        reply = self.app.get_reply(user_text)
        return user_text, reply


# The loader looks for a variable named MODULE in every module file.
MODULE = WhisperSTTModule()
