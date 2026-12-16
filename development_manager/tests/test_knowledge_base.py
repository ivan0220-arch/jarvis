from development_manager.knowledge.knowledge_base import (
    KnowledgeBase,
)


def test_record_and_get_task(kb):
    kb.record_task(
        task_id="T-001",
        agent="Architect Agent",
        description="Scan project",
        success=True,
        output={"module_count": 86},
    )

    record = kb.get_task("T-001")

    assert record is not None
    assert record.task_id == "T-001"
    assert record.agent == "Architect Agent"
    assert record.success is True
    assert record.output["module_count"] == 86
    assert record.error is None


def test_record_failed_task(kb):
    kb.record_task(
        task_id="T-002",
        agent="Developer Agent",
        description="Check syntax",
        success=False,
        output=None,
        error="file not found",
    )

    record = kb.get_task("T-002")

    assert record is not None
    assert record.success is False
    assert record.error == "file not found"


def test_list_recent_and_find_failures(kb):
    kb.record_task(
        task_id="T-001",
        agent="Architect Agent",
        description="A",
        success=True,
    )
    kb.record_task(
        task_id="T-002",
        agent="Developer Agent",
        description="B",
        success=False,
        error="boom",
    )
    kb.record_task(
        task_id="T-003",
        agent="Architect Agent",
        description="C",
        success=True,
    )

    assert kb.count_tasks() == 3
    assert len(kb.list_recent(limit=10)) == 3

    failures = kb.find_failures()
    assert len(failures) == 1
    assert failures[0].task_id == "T-002"

    arch_failures = kb.find_failures(agent="Architect Agent")
    assert len(arch_failures) == 0


def test_notes_and_restart(tmp_path):
    db_path = tmp_path / "kb.sqlite3"

    kb1 = KnowledgeBase(db_path)
    kb1.record_task(
        task_id="T-001",
        agent="Architect Agent",
        description="Scan",
        success=True,
    )
    kb1.add_note(
        scope="architecture",
        key="db_choice",
        value="SQLite for MVP",
    )

    # Имитация перезапуска
    kb2 = KnowledgeBase(db_path)

    assert kb2.count_tasks() == 1
    assert kb2.get_task("T-001") is not None

    notes = kb2.get_notes("architecture")
    assert len(notes) == 1
    assert notes[0] == ("db_choice", "SQLite for MVP")