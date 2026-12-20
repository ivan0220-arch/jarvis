import pytest

from development_manager.integrations.github_service import GitHubService


class FakeGitHubService(GitHubService):
    def __init__(self, checks):
        self.checks = checks

    def get_pull_request_checks(self, number):
        return self.checks


@pytest.mark.parametrize(
    "checks, expected",
    [
        (
            {
                "total_count": 2,
                "check_runs": [
                    {"status": "completed", "conclusion": "success"},
                    {"status": "completed", "conclusion": "success"},
                ],
            },
            True,
        ),
        (
            {
                "total_count": 1,
                "check_runs": [
                    {"status": "completed", "conclusion": "failure"},
                ],
            },
            False,
        ),
        (
            {
                "total_count": 1,
                "check_runs": [
                    {"status": "in_progress", "conclusion": None},
                ],
            },
            False,
        ),
        (
            {"total_count": 0, "check_runs": []},
            False,
        ),
        (
            {
                "total_count": 2,
                "check_runs": [
                    {"status": "completed", "conclusion": "success"},
                ],
            },
            False,
        ),
        (
            {"total_count": 1, "check_runs": [None]},
            False,
        ),
    ],
)
def test_validate_pull_request_checks(checks, expected):
    service = FakeGitHubService(checks)

    assert service.validate_pull_request_checks(123) is expected
