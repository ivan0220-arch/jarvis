
import time
from collections import deque
from pathlib import Path

import numpy as np
import soundfile as sf

from scipy.signal import butter, sosfiltfilt


class AudioInput:
    """Модуль записи и предварительной обработки речи JARVIS."""

    def __init__(
        self,
        gain=2.0,
        noise_sample_duration=0.6,
        noise_reduction_strength=0.35,
        device=None
    ):
        self.gain = gain
        self.noise_sample_duration = noise_sample_duration
        self.noise_reduction_strength = noise_reduction_strength
        self.device = device

        self.block_size = 1024
        self.pre_roll_duration = 0.3
        self.speech_timeout = 10

    def get_devices(self):
        import sounddevice as sd

        devices = sd.query_devices()
        result = ["=== АУДИОУСТРОЙСТВА JARVIS ==="]

        for index, device in enumerate(devices):
            if device["max_input_channels"] > 0:
                result.append(
                    f"Индекс: {index}\n"
                    f"Устройство: {device['name']}\n"
                    f"Каналы: {device['max_input_channels']}\n"
                    f"Частота: {device['default_samplerate']} Гц"
                )

        return "\n\n".join(result)

    def get_default_microphone(self):
        import sounddevice as sd

        device = sd.query_devices(self.device, kind="input")
        return device["name"]

    def suppress_noise(self, recording, sample_rate):
        """Удаляет низкочастотный гул, сохраняя речевой сигнал."""

        recording = np.asarray(
            recording,
            dtype=np.float32
        ).flatten()

        if len(recording) < 128:
            return recording

        sos = butter(
            3,
            70,
            btype="highpass",
            fs=sample_rate,
            output="sos"
        )

        try:
            recording = sosfiltfilt(sos, recording)
        except ValueError:
            pass

        return recording.astype(np.float32)

    def process_audio(self, recording, sample_rate):
        recording = self.suppress_noise(
            recording,
            sample_rate
        )

        recording = recording * self.gain

        recording = np.clip(
            recording,
            -0.95,
            0.95
        )

        return recording.astype(np.float32)

    def test_microphone(self, duration=5):
        import sounddevice as sd

        device_info = sd.query_devices(
            self.device,
            kind="input"
        )

        sample_rate = int(device_info["default_samplerate"])

        print(f"Запись звука: {duration} секунд...")

        recording = sd.rec(
            int(duration * sample_rate),
            samplerate=sample_rate,
            channels=1,
            dtype="float32",
            device=self.device
        )

        sd.wait()

        recording = recording.flatten()

        peak = float(np.max(np.abs(recording)))
        rms = float(np.sqrt(np.mean(recording ** 2)))

        return (
            "Проверка микрофона завершена.\n"
            f"Пиковый уровень: {peak:.4f}\n"
            f"Средний уровень: {rms:.4f}"
        )

    def record_until_silence(
        self,
        silence_duration=1.0,
        max_duration=15,
        min_duration=0.3
    ):
        import sounddevice as sd

        device_info = sd.query_devices(
            self.device,
            kind="input"
        )

        sample_rate = int(device_info["default_samplerate"])

        calibration_blocks = max(
            1,
            int(
                self.noise_sample_duration
                * sample_rate
                / self.block_size
            )
        )

        pre_roll = deque(
            maxlen=max(
                1,
                int(
                    self.pre_roll_duration
                    * sample_rate
                    / self.block_size
                )
            )
        )

        print("JARVIS ожидает голосовую команду...")

        chunks = []
        noise_levels = []

        started = False
        speech_samples = 0
        silence_samples = 0
        total_speech_samples = 0

        with sd.InputStream(
            samplerate=sample_rate,
            channels=1,
            dtype="float32",
            blocksize=self.block_size,
            device=self.device
        ) as stream:

            # Калибровка фонового шума.
            for _ in range(calibration_blocks):
                data, overflowed = stream.read(self.block_size)
                chunk = data.reshape(-1).copy()

                pre_roll.append(chunk)

                level = float(
                    np.sqrt(np.mean(chunk ** 2))
                )

                noise_levels.append(level)

                if overflowed:
                    print("Предупреждение: переполнение аудиобуфера.")

            noise_level = float(np.median(noise_levels))

            threshold = max(
                noise_level * 2.5,
                noise_level + 0.003,
                0.006
            )

            print("Говорите...")

            listening_start = time.monotonic()

            while True:
                data, overflowed = stream.read(self.block_size)
                chunk = data.reshape(-1).copy()

                now = time.monotonic()

                if overflowed:
                    print("Предупреждение: переполнение аудиобуфера.")

                level = float(
                    np.sqrt(np.mean(chunk ** 2))
                )

                if not started:
                    pre_roll.append(chunk)

                    if level >= threshold:
                        started = True
                        chunks.extend(pre_roll)
                        pre_roll.clear()

                        speech_samples = len(chunk)
                        total_speech_samples = speech_samples

                    elif now - listening_start >= self.speech_timeout:
                        break

                else:
                    chunks.append(chunk)
                    total_speech_samples += len(chunk)

                    if level < threshold:
                        silence_samples += len(chunk)
                    else:
                        silence_samples = 0
                        speech_samples += len(chunk)

                    silence_time = silence_samples / sample_rate
                    recording_time = total_speech_samples / sample_rate

                    if (
                        silence_time >= silence_duration
                        and recording_time >= min_duration
                    ):
                        break

                    if recording_time >= max_duration:
                        break

        if not chunks or not started:
            print("Речь не обнаружена.")
            return None

        recording = np.concatenate(chunks)

        processed = self.process_audio(
            recording,
            sample_rate
        )

        filename = Path("jarvis_recording.wav")

        sf.write(
            str(filename),
            processed,
            sample_rate,
            subtype="PCM_16"
        )

        print("Запись завершена.")

        return str(filename)

    def record_audio(self, duration=5):
        import sounddevice as sd

        device_info = sd.query_devices(
            self.device,
            kind="input"
        )

        sample_rate = int(device_info["default_samplerate"])

        print(
            f"JARVIS слушает {duration} секунд. "
            f"Первые {self.noise_sample_duration} секунд "
            "сохраняйте тишину."
        )

        recording = sd.rec(
            int(duration * sample_rate),
            samplerate=sample_rate,
            channels=1,
            dtype="float32",
            device=self.device
        )

        sd.wait()

        processed = self.process_audio(
            recording,
            sample_rate
        )

        filename = Path("jarvis_recording.wav")

        sf.write(
            str(filename),
            processed,
            sample_rate,
            subtype="PCM_16"
        )

        print("Обработка аудио завершена. Файл сохранён.")

        return str(filename)
