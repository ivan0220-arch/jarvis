from jarvis.core.engine import JarvisEngine
from jarvis.voice_engine.controller import VoiceController 


def main():
    jarvis = JarvisEngine()
    voice_controller = None

    print("=== J.A.R.V.I.S АКТИВИРОВАН ===")
    print(jarvis.get_status())

    while True:
        try:
            command = input("\nJARVIS ожидает команду: ")
            if command.lower().strip() == "голос":
                if voice_controller is None:
                    voice_controller = VoiceController(jarvis)

                voice_controller.start()
                continue

            response = jarvis.process_command(command)

            print(response)

            if command.lower().strip() == "выход":
                break

        except KeyboardInterrupt:
            print("\nЗавершение работы по запросу пользователя.")
            jarvis.logger.info("Работа JARVIS прервана пользователем.")
            break

        except EOFError:
            print("\nПолучен сигнал завершения ввода.")
            jarvis.logger.warning("Поток ввода завершён.")
            break

        except Exception:
            jarvis.logger.exception("Критическая ошибка основного цикла.")
            print("Произошла системная ошибка. Подробности записаны в журнал.")

    print("J.A.R.V.I.S остановлен.")


if __name__ == "__main__":
    main()