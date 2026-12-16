
import pyttsx3


class TextToSpeech:

    def __init__(self, language="ru"):
        self.engine = pyttsx3.init()

        self.voices = {
            "ru": (
                "HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Speech\\Voices\\Tokens\\TTS_MS_RU-RU_IRINA_11.0"
            ),
            "en": (
                "HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Speech\\Voices\\Tokens\\TTS_MS_EN-US_ZIRA_11.0"
            )
        }

        self.language = language
        self.rate = 175
        self.volume = 1.0

        self.engine.setProperty("rate", self.rate)
        self.engine.setProperty("volume", self.volume)

        self.set_language(language)

    def set_language(self, language):
        if language not in self.voices:
            raise ValueError(
                "Поддерживаются только языки ru и en."
            )

        self.language = language

        self.engine.setProperty(
            "voice",
            self.voices[language]
        )

    def set_rate(self, rate):
        self.rate = max(100, min(250, rate))
        self.engine.setProperty("rate", self.rate)

    def set_volume(self, volume):
        self.volume = max(0.0, min(1.0, volume))
        self.engine.setProperty("volume", self.volume)

    def speak(self, text, language=None):
        if not text or not text.strip():
            return

        if language:
            self.set_language(language)

        self.engine.say(text)
        self.engine.runAndWait()

    def stop(self):
        self.engine.stop()
