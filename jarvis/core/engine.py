
from jarvis.commands.dispatcher import CommandDispatcher
from jarvis.core.system_info import SystemInfo
from jarvis.core.logger import JarvisLogger
import asyncio

from development_manager.core.tool import ToolRegistry
from development_manager.tools import register_all_tools
from jarvis.core.tool_bridge import JarvisToolBridge
from jarvis.voice_engine.processing.command_learner import (
    CommandLearner,
) 
class JarvisEngine:

    def __init__(self):
        self.name = "J.A.R.V.I.S"
        self.status = "Активен"

        self.logger = JarvisLogger()
        self.logger.info("JARVIS запущен.")

        self.system_info = SystemInfo()
        self.dispatcher = CommandDispatcher()
        self.tools = ToolRegistry()
        register_all_tools(self.tools)
        self.tool_bridge = JarvisToolBridge(self.tools)
        self.command_learner = CommandLearner(
            "jarvis/storage/command_aliases.sqlite3"
        )

        self.dispatcher.register("статус", self.get_status)
        self.dispatcher.register("привет", self.greet)
        self.dispatcher.register("тест", self.run_test)
        self.dispatcher.register("помощь", self.show_help)
        self.dispatcher.register("система", self.show_system_info)
        self.dispatcher.register("ресурсы", self.show_resources)
        self.dispatcher.register("диагностика", self.run_diagnostics)
        self.dispatcher.register("диски", self.show_disks)
        self.dispatcher.register("журнал", self.show_logs)
        self.dispatcher.register("инструменты", self.list_tools)
        self.dispatcher.register("инструмент", self.run_tool)
        self.dispatcher.register("запомни", self.learn_command)
        self.dispatcher.register("забудь", self.forget_command)
        self.dispatcher.register("алиасы", self.show_aliases)

    def get_status(self, arguments=""):
        return f"{self.name}: {self.status}"

    def greet(self, arguments=""):
        if arguments:
            return f"Здравствуйте, {arguments}. Чем могу помочь?"

        return "Здравствуйте. Чем могу помочь?"

    def run_test(self, arguments=""):
        return "Тестирование JARVIS успешно."

    def show_help(self, arguments=""):
        return (
            "Доступные команды J.A.R.V.I.S:\n\n"
            "ОСНОВНЫЕ КОМАНДЫ\n"
            "статус — состояние JARVIS\n"
            "привет — приветствие\n"
            "тест — проверка работы\n"
            "помощь — список команд\n\n"
            "СИСТЕМНАЯ ИНФОРМАЦИЯ\n"
            "система — информация о компьютере\n"
            "ресурсы — мониторинг CPU и RAM\n"
            "диски — информация о дисках\n"
            "диагностика — комплексная проверка\n\n"
            "УПРАВЛЕНИЕ\n"
            "ИНСТРУМЕНТЫ\n"
            "инструменты — список инструментов\n"
            "инструмент <name> key=value — вызов инструмента\n\n"
            "журнал — просмотр журнала событий\n"
            "выход — завершение работы"
            "ОБУЧЕНИЕ\n"
            "запомни <фраза> = <команда> — обучить JARVIS\n"
            "забудь <фраза> — удалить обученную фразу\n"
            "алиасы — список обученных фраз"
        )
            
    def show_system_info(self, arguments=""):
        return (
            f"Операционная система: {self.system_info.get_os()}\n"
            f"Версия ОС: {self.system_info.get_os_version()}\n"
            f"Архитектура: {self.system_info.get_machine()}\n"
            f"Процессор: {self.system_info.get_processor()}\n"
            f"Пользователь: {self.system_info.get_username()}"
        )

    def show_resources(self, arguments=""):
        return (
            f"Загрузка CPU: {self.system_info.get_cpu_usage()}%\n"
            f"Использование RAM: {self.system_info.get_ram_usage()}%\n"
            f"Всего RAM: {self.system_info.get_ram_total()} ГБ\n"
            f"Доступно RAM: {self.system_info.get_ram_available()} ГБ"
        )

    def run_diagnostics(self, arguments=""):
        return (
            "=== ДИАГНОСТИКА JARVIS ===\n"
            f"Состояние: {self.status}\n"
            f"ОС: {self.system_info.get_os()}\n"
            f"Процессор: {self.system_info.get_processor()}\n"
            f"Загрузка CPU: {self.system_info.get_cpu_usage()}%\n"
            f"Использование RAM: {self.system_info.get_ram_usage()}%\n"
            f"Всего RAM: {self.system_info.get_ram_total()} ГБ\n"
            f"Доступно RAM: {self.system_info.get_ram_available()} ГБ\n"
            "=== ДИАГНОСТИКА ЗАВЕРШЕНА ==="
        )

    def show_disks(self, arguments=""):
        return (
            "=== ИНФОРМАЦИЯ О ДИСКАХ ===\n"
            f"{self.system_info.get_disk_info()}\n"
            "=== ПРОВЕРКА ЗАВЕРШЕНА ==="
        )

    def show_logs(self, arguments=""):
        return (
            "=== ЖУРНАЛ JARVIS ===\n"
            f"{self.logger.get_logs()}\n"
            "=== КОНЕЦ ЖУРНАЛА ==="
        )
    def list_tools(self, arguments=""):
        names = self.tool_bridge.list_tools()
        if not names:
            return "Инструменты не зарегистрированы."
        return "Инструменты: " + ", ".join(names)

    def run_tool(self, arguments=""):
        parts = arguments.strip().split(maxsplit=1)
        if not parts:
            return "Укажите имя инструмента: инструмент <name> key=value ..."

        tool_name = parts[0]
        args: dict = {}

        if len(parts) > 1:
            for token in parts[1].split():
                if "=" in token:
                    key, value = token.split("=", 1)
                    args[key] = value

        try:
            result = asyncio.run(
                self.tool_bridge.call(tool_name, args)
            )
        except RuntimeError:
            # Если event loop уже запущен — используем его
            loop = asyncio.get_event_loop()
            result = loop.run_until_complete(
                self.tool_bridge.call(tool_name, args)
            )

        if not result["success"]:
            error = result.get("error", "unknown error")
            available = result.get("available_tools")
            if available:
                return (
                    f"Ошибка: {error}\n"
                    f"Доступно: {', '.join(available)}"
                )
            return f"Ошибка: {error}"

        return f"{result['tool']}: {result['output']}"

        def learn_command(self, arguments=""):
           if "=" not in arguments:
            return "Формат: запомни <фраза> = <команда>"

        phrase, command = arguments.split("=", 1)
        phrase = phrase.strip()
        command = command.strip()

        if not phrase or not command:
            return "Фраза и команда не могут быть пустыми."

        self.command_learner.learn(phrase, command)
        return f"Запомнено: «{phrase}» → «{command}»"

    def forget_command(self, arguments=""):
        phrase = arguments.strip()
        if not phrase:
            return "Укажите фразу: забудь <фраза>"

        if self.command_learner.forget(phrase):
            return f"Забыто: «{phrase}»"

        return f"Не найдено: «{phrase}»"

    def show_aliases(self, arguments=""):
        aliases = self.command_learner.list_aliases()
        if not aliases:
            return "Нет обученных фраз."

        lines = ["Обученные фразы:"]
        for phrase, command, hit in aliases:
            lines.append(
                f"  «{phrase}» → {command} (использований: {hit})"
            )
        return "\n".join(lines)

    def learn_command(self, arguments=""):
        if "=" not in arguments:
            return "Формат: запомни <фраза> = <команда>"

        phrase, command = arguments.split("=", 1)
        phrase = phrase.strip()
        command = command.strip()

        if not phrase or not command:
            return "Фраза и команда не могут быть пустыми."

        self.command_learner.learn(phrase, command)
        return f"Запомнено: «{phrase}» → «{command}»"

    def forget_command(self, arguments=""):
        phrase = arguments.strip()
        if not phrase:
            return "Укажите фразу: забудь <фраза>"

        if self.command_learner.forget(phrase):
            return f"Забыто: «{phrase}»"

        return f"Не найдено: «{phrase}»"

    def show_aliases(self, arguments=""):
        aliases = self.command_learner.list_aliases()
        if not aliases:
            return "Нет обученных фраз."

        lines = ["Обученные фразы:"]
        for phrase, command, hit in aliases:
            lines.append(
                f"  «{phrase}» → {command} (использований: {hit})"
            )
        return "\n".join(lines)
    
    def process_command(self, command):
        command = command.strip()

        if not command:
            return "Введите команду."

        command = command.rstrip(" .,!?:;")
        self.logger.info(f"Получена команда: {command}")

        if command.lower() == "выход":
            self.logger.info("JARVIS завершает работу.")
            return "Завершение работы."

        try:
            return self.dispatcher.execute(command)

        except Exception as error:
            self.logger.exception(
                f"Ошибка при выполнении команды: {command}"
            )
            return f"Произошла ошибка: {error}"
