import pytest

from development_manager.knowledge.feedback_store import (
    FeedbackStore,
)


def test_add_and_get(tmp_path):
    store = FeedbackStore(tmp_path / "fb.sqlite3")

    store.add(
        task_id="T-001",
        is_correct=True,
        rating=5,
        comment="good",
        source="human",
    )
    store.add(
        task_id="T-001",
        is_correct=False,
        rating=2,
        comment="bad",
        source="human",
    )

    records = store.get_for_task("T-001")

    assert len(records) == 2
    assert records[0].rating == 5
    assert records[1].is_correct is False


def test_correctness_rate(tmp_path):
    store = FeedbackStore(tmp_path / "fb.sqlite3")

    for tid, ok in [
        ("T-1", True),
        ("T-2", True),
        ("T-3", False),
        ("T-4", True),
    ]:
        store.add(task_id=tid, is_correct=ok)

    assert store.correctness_rate() == 0.75
    assert store.correctness_rate(task_ids=["T-1", "T-3"]) == 0.5


def test_average_rating(tmp_path):
    store = FeedbackStore(tmp_path / "fb.sqlite3")

    store.add(task_id="T-1", is_correct=True, rating=5)
    store.add(task_id="T-2", is_correct=True, rating=3)
    store.add(task_id="T-3", is_correct=True, rating=None)

    assert store.average_rating() == 4.0


def test_rating_validation(tmp_path):
    store = FeedbackStore(tmp_path / "fb.sqlite3")

    with pytest.raises(ValueError):
        store.add(task_id="T-1", is_correct=True, rating=6)

    with pytest.raises(ValueError):
        store.add(task_id="T-1", is_correct=True, rating=0)