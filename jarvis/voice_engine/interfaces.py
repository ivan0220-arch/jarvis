
from abc import ABC, abstractmethod


class STTInterface(ABC):
    """Базовый интерфейс распознавания речи."""

    @abstractmethod
    def transcribe(self, audio_path: str) -> dict:
        pass


class TTSInterface(ABC):
    """Базовый интерфейс синтеза речи."""

    @abstractmethod
    def speak(self, text: str, language: str = "ru"):
        pass

    @abstractmethod
    def stop(self):
        pass
