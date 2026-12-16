from jarvis.voice_engine.processing.command_learner import CommandLearner
from jarvis.voice_engine.processing.command_processor import CommandProcessor


def test_processor_without_learner(tmp_path):
    """ез learner работает как раньше (ALIASES + fuzzy)."""
    proc = CommandProcessor()

    assert proc.process("статус") == "статус"
    assert proc.process("джарвис статус") == "статус"
    assert proc.process("покажи статус") == "статус"
    assert proc.process("совсем непонятная фраза") is None


def test_processor_uses_learned_phrase(tmp_path):
    """Learner содержит фразу → process возвращает команду."""
    learner = CommandLearner(tmp_path / "aliases.sqlite3")
    learner.learn("проверь проектик", "диагностика")

    proc = CommandProcessor(learner=learner)

    assert proc.process("проверь проектик") == "диагностика"
    assert proc.process("жарвис, проверь проектик!") == "диагностика"


def test_learned_phrase_beats_aliases(tmp_path):
    """бученная фраза приоритетнее встроенных ALIASES."""
    learner = CommandLearner(tmp_path / "aliases.sqlite3")
    # ереопределяем «статус» → «диски»
    learner.learn("статус", "диски")

    proc = CommandProcessor(learner=learner)

    assert proc.process("статус") == "диски"


def test_processor_fuzzy_learned(tmp_path):
    """Learner.suggest срабатывает при опечатке (порог 0.7)."""
    learner = CommandLearner(tmp_path / "aliases.sqlite3")
    learner.learn("проверь проект полностью", "диагностика")

    proc = CommandProcessor(learner=learner)

    # печатка — не точное совпадение, но fuzzy >= 0.7
    result = proc.process("проверь проект полностю")
    assert result == "диагностика"


def test_processor_empty_input(tmp_path):
    """устой ввод → None."""
    learner = CommandLearner(tmp_path / "aliases.sqlite3")
    proc = CommandProcessor(learner=learner)

    assert proc.process("") is None
    assert proc.process("   ") is None