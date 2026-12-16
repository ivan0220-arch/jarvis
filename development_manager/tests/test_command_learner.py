from jarvis.voice_engine.processing.command_learner import (
    CommandLearner,
)


def test_learn_and_lookup(tmp_path):
    learner = CommandLearner(tmp_path / "aliases.sqlite3")

    learner.learn("проверь проект", "project_scan")

    assert learner.lookup("проверь проект") == "project_scan"
    assert learner.lookup("ПРОВЕРЬ ПРОЕКТ") == "project_scan"
    assert learner.lookup("неизвестная фраза") is None


def test_persistence(tmp_path):
    db_path = tmp_path / "aliases.sqlite3"

    learner1 = CommandLearner(db_path)
    learner1.learn("статус джарвиса", "статус")

    learner2 = CommandLearner(db_path)
    assert learner2.lookup("статус джарвиса") == "статус"


def test_forget(tmp_path):
    learner = CommandLearner(tmp_path / "aliases.sqlite3")
    learner.learn("тест", "тест")

    assert learner.forget("тест") is True
    assert learner.lookup("тест") is None
    assert learner.forget("тест") is False


def test_suggest(tmp_path):
    learner = CommandLearner(tmp_path / "aliases.sqlite3")
    learner.learn("проверь проект", "project_scan")

    assert learner.suggest("проверь проек") == "project_scan"
    assert learner.suggest("совсем другое") is None