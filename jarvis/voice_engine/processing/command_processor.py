import re
from difflib import SequenceMatcher


class CommandProcessor:
    """Нормализация и определение голосовых команд JARVIS.

    Приоритет источников:
    1. CommandLearner.lookup (обученные фразы — точное совпадение)
    2. ALIASES — точное совпадение
    3. ALIASES — fuzzy (SequenceMatcher >= 0.82)
    4. CommandLearner.suggest — fuzzy по обученным фразам (>= 0.7)
    """

    COMMANDS = {
        "статус",
        "привет",
        "тест",
        "помощь",
        "система",
        "ресурсы",
        "диагностика",
        "диски",
        "журнал",
        "выход",
    }

    ALIASES = {
        "статус": [
            "статус",
            "покажи статус",
            "какой статус",
            "состояние системы",
            "проверь состояние",
        ],
        "помощь": [
            "помощь",
            "список команд",
            "какие команды ты понимаешь",
            "что ты умеешь",
            "покажи команды",
        ],
        "система": [
            "система",
            "информация о системе",
            "покажи информацию о компьютере",
            "характеристики компьютера",
        ],
        "ресурсы": [
            "ресурсы",
            "покажи ресурсы",
            "сколько памяти используется",
            "загрузка процессора",
            "покажи нагрузку компьютера",
        ],
        "диски": [
            "диски",
            "покажи диски",
            "информация о дисках",
        ],
        "диагностика": [
            "диагностика",
            "проведи диагностику",
            "проверь систему",
            "проверка системы",
        ],
        "журнал": [
            "журнал",
            "покажи журнал",
            "журнал событий",
        ],
        "привет": [
            "привет",
            "здравствуй",
            "добрый день",
        ],
        "тест": [
            "тест",
            "проведи тест",
            "проверь работу",
        ],
        "выход": [
            "выход",
            "стоп",
            "завершить работу",
            "завершение работы",
            "остановить работу",
            "закончить работу",
        ],
    }

    WAKE_WORDS = (
        "джарвис",
        "жарвис",
        "джарвес",
        "жарвес",
    )

    def __init__(self, learner=None):
        self._learner = learner

    def normalize(self, text):
        text = text.lower().strip()
        text = re.sub(r"[^\w\s-]", "", text)
        text = re.sub(r"\s+", " ", text)

        words = text.split()

        if words and words[0] in self.WAKE_WORDS:
            words.pop(0)

        return " ".join(words).strip()

    def process(self, text):
        normalized = self.normalize(text)

        if not normalized:
            return None

        # 1. Обученные фразы — точное совпадение (высший приоритет)
        if self._learner is not None:
            learned = self._learner.lookup(normalized)
            if learned is not None:
                return learned

        # 2. Встроенные ALIASES — точное совпадение
        for command, phrases in self.ALIASES.items():
            if normalized in phrases:
                return command

        # 3. Встроенные ALIASES — fuzzy
        best_command = None
        best_score = 0.0

        for command, phrases in self.ALIASES.items():
            for phrase in phrases:
                score = SequenceMatcher(None, normalized, phrase).ratio()
                if score > best_score:
                    best_score = score
                    best_command = command

        if best_score >= 0.82:
            return best_command

        # 4. Обученные фразы — fuzzy (более мягкий порог)
        if self._learner is not None:
            suggested = self._learner.suggest(normalized, threshold=0.7)
            if suggested is not None:
                return suggested

        return None