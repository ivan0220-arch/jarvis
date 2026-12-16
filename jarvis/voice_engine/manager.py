
class VoiceManager:

    def __init__(self):
        self.stt_models = {}
        self.tts_models = {}

        self.active_stt = None
        self.active_tts = None

    def register_stt(self, name, model):
        self.stt_models[name] = model

    def register_tts(self, name, model):
        self.tts_models[name] = model

    def select_stt(self, name):
        if name not in self.stt_models:
            raise ValueError(f"STT-модель не найдена: {name}")

        self.active_stt = self.stt_models[name]

    def select_tts(self, name):
        if name not in self.tts_models:
            raise ValueError(f"TTS-модель не найдена: {name}")

        self.active_tts = self.tts_models[name]

    def transcribe(self, audio_path):
        if self.active_stt is None:
            raise RuntimeError("STT-модель не выбрана.")

        return self.active_stt.transcribe(audio_path)

    def speak(self, text, language="ru"):
        if self.active_tts is None:
            raise RuntimeError("TTS-модель не выбрана.")

        return self.active_tts.speak(text, language)

    def stop(self):
        if self.active_tts is not None:
            self.active_tts.stop()
