
from pathlib import Path

from jarvis.voice.audio_input import AudioInput
from jarvis.voice_engine.engine import VoiceEngine


class VoiceController:
    """Голосовой контроллер платформы J.A.R.V.I.S."""

    def __init__(self, jarvis_engine):
        self.jarvis = jarvis_engine
        self.voice = VoiceEngine()
        self.audio = AudioInput()

        self.running = False

    def start(self):
        print("\n=== J.A.R.V.I.S VOICE ENGINE 2.1 ===")

        try:
            print("Инициализация голосового движка...")
            self.voice.initialize()

            print("Голосовой движок готов.")

            self.running = True
            self.voice.speak("Голосовая система активирована.")

            while self.running:
                try:
                    print("\nОжидание голосовой команды...")

                    audio_path = self.audio.record_until_silence()

                    if not audio_path:
                        print("Речь не обнаружена.")
                        continue

                    if not Path(audio_path).is_file():
                        print("Аудиофайл не найден.")
                        continue

                    result = self.voice.transcribe(audio_path)

                    raw_command = result.get("text", "")
                    language = result.get("language", "ru")

                    print(f"Распознано: {raw_command}")

                    outcome = self.jarvis.process_command_result(raw_command)

                    if not outcome.recognized:
                        print("Команда не распознана или недостаточно уверенно определена.")
                        continue

                    print(f"Язык: {language}")

                    if outcome.exit_requested:
                        response = "Голосовой режим завершён."
                        print(f"JARVIS: {response}")
                        self.voice.speak(response)
                        break

                    response = outcome.response

                    if response:
                        print(f"JARVIS: {response}")
                        self.voice.speak(str(response), language="ru")

                except KeyboardInterrupt:
                    print("\nОстановка голосового режима.")
                    break

                except Exception as error:
                    print(f"Ошибка голосового цикла: {error}")

        except Exception as error:
            print(f"Ошибка запуска голосовой системы: {error}")

        finally:
            self.running = False
            self.voice.stop()
            print("Голосовой режим остановлен.")
