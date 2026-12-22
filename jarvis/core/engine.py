
from jarvis.voice_engine.processing.command_processor import CommandProcessor
from jarvis.commands.dispatcher import CommandDispatcher
from jarvis.core.system_info import SystemInfo
from jarvis.core.logger import JarvisLogger
import asyncio
from dataclasses import dataclass

from development_manager.core.tool import ToolRegistry
from development_manager.tools import register_all_tools
from jarvis.core.tool_bridge import JarvisToolBridge
from jarvis.voice_engine.processing.command_learner import (
    CommandLearner,
) 
@dataclass(frozen=True)
class CommandOutcome:
    response: str
    recognized: bool = True
    exit_requested: bool = False
    success: bool = True
    error: str | None = None


class JarvisEngine:

    def __init__(self, *, tools: ToolRegistry | None = None):
        self.name = "J.A.R.V.I.S"
        self.status = "Активен"

        self.logger = JarvisLogger()
        self.logger.info("JARVIS запущен.")

        self.system_info = SystemInfo()
        self.dispatcher = CommandDispatcher()
        if tools is None:
            self.tools = ToolRegistry()
            register_all_tools(self.tools)
        else:
            self.tools = tools
        self.tool_bridge = JarvisToolBridge(self.tools)
        self.command_learner = CommandLearner(
            "jarvis/storage/command_aliases.sqlite3"
        )
        self.command_processor = CommandProcessor(
            learner=self.command_learner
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
        return self.run_tool_result(arguments).response

    def run_tool_result(self, arguments=""):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError(
                "Use async_run_tool() inside a running event loop"
            )

        return asyncio.run(self.async_run_tool_result(arguments))



    def learn_command(self, arguments=""):
        return self._learn_command_result(arguments).response

    def _learn_command_result(self, arguments=""):
        if "=" not in arguments:
            return self._failed_outcome(
                "Формат: запомни <фраза> = <команда>"
            )

        phrase, command = arguments.split("=", 1)
        phrase = phrase.strip()
        command = command.strip()

        if not phrase or not command:
            return self._failed_outcome(
                "Фраза и команда не могут быть пустыми."
            )

        self.command_learner.learn(phrase, command)

        return CommandOutcome(
            response=f"Запомнено: «{phrase}» → «{command}»"
        )

    def forget_command(self, arguments=""):
        return self._forget_command_result(arguments).response

    def _forget_command_result(self, arguments=""):
        phrase = arguments.strip()

        if not phrase:
            return self._failed_outcome(
                "Укажите фразу: забудь <фраза>"
            )

        if self.command_learner.forget(phrase):
            return CommandOutcome(response=f"Забыто: «{phrase}»")

        return self._failed_outcome(f"Не найдено: «{phrase}»")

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

    def _prepare_command(self, command):
        command = command.strip().rstrip(" .,!?:;")

        if not command:
            return None, "Введите команду.", False

        self.logger.info(f"Получена команда: {command}")

        raw_name = command.split(maxsplit=1)[0].lower()

        commands_with_arguments = {
            "привет",
            "инструменты",
            "инструмент",
            "запомни",
            "забудь",
            "алиасы",
        }

        if raw_name not in commands_with_arguments:
            processed = self.command_processor.process(command)

            if not processed:
                return None, "Команда не распознана.", False

            command = processed.strip()

        if command.lower() == "выход":
            self.logger.info("JARVIS завершает работу.")
            return None, "Завершение работы.", True

        return command, None, False

    @staticmethod
    def _failed_outcome(response, error=None, recognized=True):
        return CommandOutcome(
            response=response,
            success=False,
            recognized=recognized,
            error=error or response,
        )

    @staticmethod
    def _split_command(command):
        parts = command.split(maxsplit=1)
        return parts[0].lower(), parts[1] if len(parts) > 1 else ""

    def _prepare_outcome(self, command):
        prepared, response, exiting = self._prepare_command(command)

        if response is None:
            return prepared, None

        if exiting:
            return None, CommandOutcome(
                response=response,
                exit_requested=True,
            )

        return None, self._failed_outcome(
            response,
            recognized=False,
        )

    def _dispatch_regular_result(self, command, name, arguments):
        if name == "запомни":
            return self._learn_command_result(arguments)

        if name == "забудь":
            return self._forget_command_result(arguments)

        if name not in self.dispatcher.commands:
            return self._failed_outcome(
                "Команда не распознана.",
                recognized=False,
            )

        return CommandOutcome(
            response=self.dispatcher.execute(command)
        )

    def _command_exception(self, command, error):
        self.logger.exception(
            f"Ошибка при выполнении команды: {command}"
        )

        return self._failed_outcome(
            f"Произошла ошибка: {error}",
            error=str(error),
        )

    def process_command(self, command):
        return self.process_command_result(command).response

    def process_command_result(self, command):
        try:
            prepared, outcome = self._prepare_outcome(command)

            if outcome is not None:
                return outcome

            name, arguments = self._split_command(prepared)

            if name == "инструмент":
                return self.run_tool_result(arguments)

            return self._dispatch_regular_result(
                prepared, name, arguments
            )

        except Exception as error:
            return self._command_exception(command, error)

    async def async_run_tool(self, arguments=""):
        outcome = await self.async_run_tool_result(arguments)
        return outcome.response

    async def async_run_tool_result(self, arguments=""):
        parts = arguments.strip().split(maxsplit=1)

        if not parts:
            return self._failed_outcome(
                "Укажите имя инструмента: инструмент <name> key=value ..."
            )

        tool_name = parts[0]
        args = {}

        if len(parts) > 1:
            for token in parts[1].split():
                if "=" in token:
                    key, value = token.split("=", 1)
                    args[key] = value

        result = await self.tool_bridge.call(tool_name, args)

        if not result["success"]:
            error = str(result.get("error") or "unknown error")
            available = result.get("available_tools")
            response = f"Ошибка: {error}"

            if available:
                response += f"\nДоступно: {', '.join(available)}"

            return self._failed_outcome(response, error=error)

        return CommandOutcome(
            response=f"{result['tool']}: {result['output']}"
        )

    async def async_process_command(self, command):
        outcome = await self.async_process_command_result(command)
        return outcome.response

    async def async_process_command_result(self, command):
        try:
            prepared, outcome = self._prepare_outcome(command)

            if outcome is not None:
                return outcome

            name, arguments = self._split_command(prepared)

            if name == "инструмент":
                return await self.async_run_tool_result(arguments)

            return self._dispatch_regular_result(
                prepared, name, arguments
            )

        except Exception as error:
            return self._command_exception(command, error)
