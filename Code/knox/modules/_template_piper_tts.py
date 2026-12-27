"""Template for a Piper text-to-speech module.

Copy to `piper_tts.py` and set `enabled = True` when Piper is installed.
"""

import subprocess

from .base import KnoxModule


class PiperTTSModule(KnoxModule):
    name = "piper_tts"
    description = "Speaks text aloud with Piper TTS."
    version = "0.1.0"
    enabled = False  # change to True when Piper is installed

    model_path = "voices/en_US-lessac-medium.onnx"

    def setup(self, app):
        self.app = app

    def speak(self, text):
        text = str(text).strip()
        if not text:
            return
        subprocess.run(
            ["piper", "--model", self.model_path],
            input=text.encode("utf-8"),
            check=False,
        )

    def speak_reply(self, user_text):
        reply = self.app.get_reply(user_text)
        self.speak(reply)
        return reply


MODULE = PiperTTSModule()
