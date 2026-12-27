from concurrent.futures import ThreadPoolExecutor

import pytest

from development_manager.knowledge.token_usage import (
    TokenUsageTracker,
)


@pytest.fixture
def tracker(tmp_path):
    return TokenUsageTracker(
        tmp_path / "usage.sqlite3"
    )


def test_create_reservation(tracker):
    reservation = tracker.reserve(0.25, 1.0)

    assert reservation
    assert tracker.reserved_cost() == 0.25


def test_reservations_limit_budget(tracker):
    assert tracker.reserve(0.75, 1.0)
    assert tracker.reserve(0.50, 1.0) is None
    assert tracker.reserved_cost() == 0.75


def test_spent_cost_limits_reservation(tracker):
    tracker.record(
        agent="test",
        model="test-model",
        tokens_in=1000000,
        tokens_out=0,
        pricing_override=(0.5, 1.0),
    )

    assert tracker.reserve(0.75, 1.0) is None
    assert tracker.reserve(0.25, 1.0)


def test_release_reservation(tracker):
    reservation = tracker.reserve(0.5, 1.0)

    assert tracker.release_reservation(reservation)
    assert tracker.reserved_cost() == 0
    assert not tracker.release_reservation(reservation)


def test_settle_reservation(tracker):
    reservation = tracker.reserve(0.5, 1.0)

    cost = tracker.record(
        agent="Architect Agent",
        model="test-model",
        tokens_in=1000,
        tokens_out=1000,
        pricing_override=(2.0, 8.0),
        reservation_id=reservation,
    )

    assert cost == pytest.approx(0.01)
    assert tracker.total_cost() == pytest.approx(0.01)
    assert tracker.reserved_cost() == 0


def test_reservation_cannot_be_settled_twice(tracker):
    reservation = tracker.reserve(0.5, 1.0)

    arguments = {
        "agent": "test",
        "model": "test-model",
        "tokens_in": 1000,
        "tokens_out": 1000,
        "pricing_override": (2.0, 8.0),
        "reservation_id": reservation,
    }

    tracker.record(**arguments)

    with pytest.raises(ValueError):
        tracker.record(**arguments)

    assert tracker.total_cost() == pytest.approx(0.01)


def test_invalid_usage_preserves_reservation(tracker):
    reservation = tracker.reserve(0.5, 1.0)

    with pytest.raises(ValueError):
        tracker.record(
            agent="test",
            model="test-model",
            tokens_in=-1,
            tokens_out=1000,
            pricing_override=(2.0, 8.0),
            reservation_id=reservation,
        )

    assert tracker.reserved_cost() == 0.5
    assert tracker.total_cost() == 0


def test_reservation_survives_restart(tracker):
    reservation = tracker.reserve(0.75, 1.0)

    restarted = TokenUsageTracker(tracker.db_path)

    assert restarted.reserved_cost() == 0.75
    assert restarted.reserve(0.5, 1.0) is None
    assert restarted.release_reservation(reservation)


def test_concurrent_budget_reservations(tracker):
    def reserve():
        instance = TokenUsageTracker(tracker.db_path)

        return instance.reserve(0.25, 1.0)

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(
            lambda _: reserve(),
            range(20),
        ))

    successful = [
        item for item in results
        if item is not None
    ]

    assert len(successful) == 4
    assert len(set(successful)) == 4
    assert tracker.reserved_cost() == 1.0


@pytest.mark.parametrize(
    "amount",
    [0, -1, True, float("nan"), float("inf")],
)
def test_invalid_reservation_amount(tracker, amount):
    with pytest.raises(ValueError):
        tracker.reserve(amount, 1.0)


def test_actual_cost_is_recorded_even_if_higher(tracker):
    reservation = tracker.reserve(0.01, 1.0)

    cost = tracker.record(
        agent="test",
        model="test-model",
        tokens_in=1000000,
        tokens_out=0,
        pricing_override=(2.0, 8.0),
        reservation_id=reservation,
    )

    assert cost == 2.0
    assert tracker.total_cost() == 2.0
    assert tracker.reserved_cost() == 0
    assert tracker.reserve(0.01, 1.0) is None
