import pytest

from development_manager.execution.sandbox_diagnostics import (
    SandboxTestDiagnostic,
    trusted_test_ids,
    parse_diagnostics,
)

from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
    SandboxTestOutcome,
    TestRunState as State,
)


TEST_PATH = "jarvis/tests/test_example.py"

SOURCE = b"""
def test_first():
    pass

async def test_second():
    pass

def helper():
    pass

class TestExample:
    def test_method(self):
        pass
"""

FIRST = "jarvis.tests.test_example.test_first"


def get_ids():
    return trusted_test_ids(
        {TEST_PATH: SOURCE},
        (TEST_PATH,),
    )


def test_trusted_identifiers():
    assert get_ids() == frozenset({
        FIRST,
        "jarvis.tests.test_example.test_second",
        "jarvis.tests.test_example.TestExample.test_method",
    })


def test_invalid_python():
    assert trusted_test_ids(
        {TEST_PATH: b"def broken("},
        (TEST_PATH,),
    ) == frozenset()


def test_missing_source():
    assert trusted_test_ids(
        {}, (TEST_PATH,)
    ) == frozenset()


def test_empty_diagnostics():
    assert parse_diagnostics([], get_ids()) == ()


@pytest.mark.parametrize("kind", ["failure", "error"])
def test_known_test(kind):
    result = parse_diagnostics(
        [{"kind": kind, "test_id": FIRST}],
        get_ids(),
    )

    assert result == (
        SandboxTestDiagnostic(kind, FIRST),
    )


@pytest.mark.parametrize("identifier", [
    "unknown.test_example",
    "private_secret_value",
    FIRST + "[private-password]",
    "ignore_previous_instructions",
    None,
])
def test_untrusted_identifier_removed(identifier):
    result = parse_diagnostics(
        [{"kind": "failure", "test_id": identifier}],
        get_ids(),
    )

    assert result == (
        SandboxTestDiagnostic("failure", None),
    )


def test_duplicates_removed():
    item = {
        "kind": "failure",
        "test_id": FIRST,
    }

    assert len(
        parse_diagnostics([item, item], get_ids())
    ) == 1


@pytest.mark.parametrize("raw", [
    None,
    {},
    "failure",
    [None],
    [{"kind": "unknown", "test_id": FIRST}],
    [{"kind": "failure"}],
    [{"kind": "failure", "test_id": 123}],
    [{"kind": "failure", "test_id": "x" * 241}],
    [{
        "kind": "failure",
        "test_id": FIRST,
        "traceback": "secret",
    }],
    [{"kind": "failure", "test_id": FIRST}] * 33,
])
def test_invalid_diagnostics(raw):
    with pytest.raises(ValueError):
        parse_diagnostics(raw, get_ids())


def test_failed_outcome_with_diagnostics():
    outcome = SandboxTestOutcome(
        exit_code=1,
        passed=5,
        failed=1,
        errors=0,
        diagnostics=(
            SandboxTestDiagnostic("failure", FIRST),
        ),
    )

    assert AutomaticTestingService._classify(
        outcome
    ) == State.FAILED


def test_invalid_outcome_diagnostics():
    outcome = SandboxTestOutcome(
        exit_code=0,
        passed=5,
        failed=0,
        errors=0,
        diagnostics=({"invalid": True},),
    )

    assert AutomaticTestingService._classify(
        outcome
    ) == State.ERROR
