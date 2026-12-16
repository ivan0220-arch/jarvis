
from pathlib import Path

from jarvis.voice.audio_input import AudioInput
from jarvis.voice_engine.engine import VoiceEngine
from jarvis.voice_engine.processing.command_learner import CommandLearner
from jarvis.voice_engine.processing.command_processor import CommandProcessor


class VoiceController:
    """Голосовой контроллер платформы J.A.R.V.I.S."""

    def __init__(self, jarvis_engine):
        self.jarvis = jarvis_engine
        self.voice = VoiceEngine()
        self.audio = AudioInput()

        # #107: подключаем обученные фразы к голосовому режиму
        self.command_learner = CommandLearner(
            "jarvis/storage/command_aliases.sqlite3"
        )
        self.command_processor = CommandProcessor(
            learner=self.command_learner
        )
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

                    command = self.command_processor.process(raw_command)

                    if command is None:
                        print("Команда не распознана или недостаточно уверенно определена.")
                        continue

                    print(f"Команда: {command}")
                    print(f"Язык: {language}")

                    if command == "выход":
                        response = "Голосовой режим завершён."
                        print(f"JARVIS: {response}")
                        self.voice.speak(response)
                        break

                    response = self.jarvis.process_command(command)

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
