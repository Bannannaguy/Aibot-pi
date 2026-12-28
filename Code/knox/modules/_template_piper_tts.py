"""Template for a Piper text-to-speech module.

Copy this file to `piper_tts.py` and set `enabled = True` to let `main.py`
start it automatically. It uses the shared TTS code in `Code/knox/tts.py`, so
you do not need to repeat the Piper setup here.
"""

from .. import tts
from .base import KnoxModule


class PiperTTSModule(KnoxModule):
    name = "piper_tts"
    description = "Speaks text aloud with Piper TTS."
    version = "0.1.0"
    enabled = False  # change to True to auto-start this module

    def setup(self, app):
        # `app` is the Knox backend; keep it so speak_reply() can call Knox.
        self.app = app

    def speak(self, text):
        # Speak through the shared Piper helper (see Code/knox/tts.py).
        return tts.speak(text)

    def speak_reply(self, user_text):
        # Ask Knox for a reply, then say it out loud.
        reply = self.app.get_reply(user_text)
        self.speak(reply)
        return reply


# The loader looks for a variable named MODULE in every module file.
MODULE = PiperTTSModule()
