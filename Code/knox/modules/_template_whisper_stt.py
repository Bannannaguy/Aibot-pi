"""Template for a Whisper speech-to-text module.

Copy to `whisper_stt.py` and set `enabled = True` when faster-whisper is
installed.
"""

from .base import KnoxModule


class WhisperSTTModule(KnoxModule):
    name = "whisper_stt"
    description = "Transcribes recorded audio with faster-whisper."
    version = "0.1.0"
    enabled = False  # change to True when faster-whisper is installed

    model_size = "base"

    def setup(self, app):
        self.app = app
        self.model = None

    def load_model(self):
        if self.model is None:
            from faster_whisper import WhisperModel

            self.model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type="int8",
            )
        return self.model

    def transcribe(self, audio_path):
        model = self.load_model()
        segments, _ = model.transcribe(str(audio_path))
        return " ".join(segment.text.strip() for segment in segments).strip()

    def transcribe_and_reply(self, audio_path):
        user_text = self.transcribe(audio_path)
        reply = self.app.get_reply(user_text)
        return user_text, reply


MODULE = WhisperSTTModule()
