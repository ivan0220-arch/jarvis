
from jarvis.voice_engine.manager import VoiceManager
from jarvis.voice_engine.config import VOICE_CONFIG
from jarvis.voice_engine.tts.silero_adapter import SileroAdapter 

class VoiceEngine:

    def __init__(self):
        self.manager = VoiceManager()
        self.config = VOICE_CONFIG.copy()

        self.initialized = False

    def initialize(self):
        from jarvis.voice_engine.stt.faster_whisper_adapter import (
            FasterWhisperAdapter
        )

        stt_config = self.config["stt"]

        stt = FasterWhisperAdapter(
            model_size=stt_config["model_size"],
            device=stt_config["device"],
            compute_type=stt_config["compute_type"]
        )

        self.manager.register_stt(
            "faster_whisper",
            stt
        )

        self.manager.select_stt(
            stt_config["active_model"]
        )
        tts_config = self.config["tts"]

        tts = SileroAdapter()

        self.manager.register_tts(
        "silero",
        tts
        )

        self.manager.select_tts(
        tts_config["active_model"]
        )
        self.initialized = True

    def transcribe(self, audio_path):
        if not self.initialized:
            raise RuntimeError(
                "Голосовой движок не инициализирован."
            )

        return self.manager.transcribe(audio_path)

    def register_tts(self, name, adapter):
        self.manager.register_tts(name, adapter)

    def select_tts(self, name):
        self.manager.select_tts(name)

    def speak(self, text, language="ru"):
        return self.manager.speak(text, language)

    def stop(self):
        self.manager.stop()
