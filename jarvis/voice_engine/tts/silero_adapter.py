
from pathlib import Path
from threading import Lock

import numpy as np
import torch

from jarvis.voice_engine.interfaces import TTSInterface


class SileroAdapter(TTSInterface):
    """Локальный адаптер Silero TTS для JARVIS."""

    def __init__(self):
        self.device = torch.device("cpu")
        self.sample_rate = 48000
        self.speaker = "aidar"

        self.model_path = (
            Path(__file__).resolve().parents[3]
            / "models"
            / "tts"
            / "silero"
            / "v5_6_ru.pt"
        )

        torch.set_num_threads(2)

        self.model = None
        self.importer = None

        self._model_lock = Lock()
        self._playback_lock = Lock()

    def load_model(self):
        """Загрузка модели из локального файла."""

        if self.model is not None:
            return self.model

        with self._model_lock:
            if self.model is not None:
                return self.model

            if not self.model_path.is_file():
                raise FileNotFoundError(
                    f"Файл Silero не найден: {self.model_path}"
                )

            try:
                self.importer = torch.package.PackageImporter(
                    str(self.model_path)
                )

                self.model = self.importer.load_pickle(
                    "tts_models",
                    "model"
                )

                self.model.to(self.device)

                if self.speaker not in self.model.speakers:
                    raise RuntimeError(
                        f"Голос не найден: {self.speaker}"
                    )

                return self.model

            except Exception as error:
                self.model = None
                self.importer = None

                raise RuntimeError(
                    f"Не удалось загрузить Silero: {error}"
                ) from error

    def speak(self, text: str, language: str = "ru"):
        """Синтез и воспроизведение речи."""

        if not text or not text.strip():
            return

        language = language.lower().split("-")[0]

        if language != "ru":
            raise ValueError(
                "Текущая модель Silero поддерживает только русский язык."
            )

        import sounddevice as sd

        model = self.load_model()

        try:
            audio = model.apply_tts(
                text=text.strip(),
                speaker=self.speaker,
                sample_rate=self.sample_rate
            )

            audio = audio.detach().cpu().numpy()
            audio = np.asarray(audio, dtype=np.float32).reshape(-1)

            if audio.size == 0:
                raise RuntimeError("Модель вернула пустой аудиосигнал.")

            if not np.isfinite(audio).all():
                raise RuntimeError("Аудиосигнал содержит некорректные значения.")

            with self._playback_lock:
                sd.play(audio, samplerate=self.sample_rate)
                sd.wait()

        except Exception as error:
            sd.stop()
            raise RuntimeError(
                f"Ошибка синтеза или воспроизведения речи: {error}"
            ) from error

    def stop(self):
        """Немедленная остановка воспроизведения."""

        import sounddevice as sd

        sd.stop()
