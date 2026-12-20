
from __future__ import annotations

import httpx

from development_manager.integrations.github_config import GitHubConfig


class GitHubServiceError(RuntimeError):
    """Ошибка взаимодействия с GitHub API."""


class GitHubService:
    API_URL = "https://api.github.com"

    def __init__(
        self,
        config: GitHubConfig | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.config = config or GitHubConfig()
        self.timeout = timeout

    def _headers(
        self,
        accept: str = "application/vnd.github+json",
    ) -> dict[str, str]:
        return {
            "Accept": accept,
            "Authorization": f"Bearer {self.config.token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _request(
        self,
        method: str,
        endpoint: str,
        *,
        json: dict | None = None,
        accept: str = "application/vnd.github+json",
    ) -> dict | list:
        if not self.config.token:
            raise GitHubServiceError(
                "GitHub token is not configured"
            )

        url = (
            f"{self.API_URL}/repos/"
            f"{self.config.full_name}/{endpoint}"
        )

        try:
            response = httpx.request(
                method,
                url,
                headers=self._headers(accept),
                json=json,
                timeout=self.timeout,
            )
        except httpx.TimeoutException as exc:
            raise GitHubServiceError(
                "GitHub API request timed out"
            ) from exc
        except httpx.HTTPError as exc:
            raise GitHubServiceError(
                "GitHub API connection failed"
            ) from exc

        if response.status_code >= 400:
            try:
                payload = response.json()
                message = payload.get(
                    "message",
                    "GitHub API error",
                )
            except ValueError:
                message = "GitHub API error"

            raise GitHubServiceError(
                f"GitHub API returned {response.status_code}: {message}"
            )

        if not response.content:
            return {}

        try:
            return response.json()
        except ValueError as exc:
            raise GitHubServiceError(
                "GitHub API returned invalid JSON"
            ) from exc

    def create_pull_request(
        self,
        title: str,
        body: str,
        head: str,
        draft: bool = False,
    ) -> dict:
        if not isinstance(title, str) or not title.strip():
            raise GitHubServiceError(
                "Pull request title must not be empty"
            )

        if not isinstance(head, str) or not head.strip():
            raise GitHubServiceError(
                "Pull request head must not be empty"
            )

        if not isinstance(body, str):
            raise GitHubServiceError(
                "Pull request body must be a string"
            )

        if not isinstance(draft, bool):
            raise GitHubServiceError(
                "Draft argument must be a boolean"
            )

        result = self._request(
            "POST",
            "pulls",
            json={
                "title": title.strip(),
                "body": body,
                "head": head.strip(),
                "base": self.config.base_branch,
                "draft": draft,
            },
        )

        if not isinstance(result, dict):
            raise GitHubServiceError(
                "Unexpected pull request response"
            )

        return result

    def get_pull_request(self, number: int) -> dict:
        self._validate_pr_number(number)

        result = self._request(
            "GET",
            f"pulls/{number}",
        )

        if not isinstance(result, dict):
            raise GitHubServiceError(
                "Unexpected pull request response"
            )

        return result

    def list_pull_requests(
        self,
        state: str = "open",
    ) -> list[dict]:
        if state not in {"open", "closed", "all"}:
            raise GitHubServiceError(
                "Invalid pull request state"
            )

        result = self._request(
            "GET",
            f"pulls?state={state}",
        )

        if not isinstance(result, list):
            raise GitHubServiceError(
                "Unexpected pull request response"
            )

        return result

    def get_pull_request_diff(self, number: int) -> str:
        self._validate_pr_number(number)

        if not self.config.token:
            raise GitHubServiceError(
                "GitHub token is not configured"
            )

        url = (
            f"{self.API_URL}/repos/"
            f"{self.config.full_name}/pulls/{number}"
        )

        try:
            response = httpx.get(
                url,
                headers=self._headers(
                    "application/vnd.github.diff"
                ),
                timeout=self.timeout,
            )
        except httpx.TimeoutException as exc:
            raise GitHubServiceError(
                "GitHub API request timed out"
            ) from exc
        except httpx.HTTPError as exc:
            raise GitHubServiceError(
                "GitHub API connection failed"
            ) from exc

        if response.status_code >= 400:
            raise GitHubServiceError(
                f"GitHub API returned {response.status_code}"
            )

        return response.text

    def get_pull_request_files(self, number: int) -> list[dict]:
        self._validate_pr_number(number)

        result = self._request(
            "GET",
            f"pulls/{number}/files?per_page=100",
        )

        if not isinstance(result, list):
            raise GitHubServiceError(
                "Unexpected pull request files response"
            )

        return result

    def get_pull_request_checks(self, number: int) -> dict:
        self._validate_pr_number(number)

        pull_request = self.get_pull_request(number)
        head = pull_request.get("head", {})
        sha = head.get("sha")

        if not isinstance(sha, str) or not sha.strip():
            raise GitHubServiceError(
                "Pull request head SHA is missing"
            )

        result = self._request(
            "GET",
            f"commits/{sha}/check-runs?per_page=100",
        )

        if not isinstance(result, dict):
            raise GitHubServiceError(
                "Unexpected check runs response"
            )

        return result

    def validate_pull_request_checks(self, number: int) -> bool:
        checks = self.get_pull_request_checks(number)

        total_count = checks.get("total_count", 0)
        check_runs = checks.get("check_runs", [])

        if not isinstance(total_count, int) or total_count <= 0:
            return False

        if not isinstance(check_runs, list) or not check_runs:
            return False

        if len(check_runs) != total_count:
            return False

        return all(
            isinstance(check, dict)
            and check.get("status") == "completed"
            and check.get("conclusion") == "success"
            for check in check_runs
        )

    def get_pull_request_reviews(self, number: int) -> list[dict]:
        self._validate_pr_number(number)

        result = self._request(
            "GET",
            f"pulls/{number}/reviews?per_page=100",
        )

        if not isinstance(result, list):
            raise GitHubServiceError(
                "Unexpected pull request reviews response"
            )

        return result
    def validate_pull_request_reviews(self, number: int) -> bool:
        reviews = self.get_pull_request_reviews(number)

        if not reviews:
            return False

        latest_reviews = {}

        for review in reviews:
            if not isinstance(review, dict):
                return False

            user = review.get("user")
            state = review.get("state")

            if not isinstance(user, dict):
                return False

            login = user.get("login")

            if not isinstance(login, str) or not login:
                return False

            latest_reviews[login] = state

        if any(
            state == "CHANGES_REQUESTED"
            for state in latest_reviews.values()
        ):
            return False

        return any(
            state == "APPROVED"
            for state in latest_reviews.values()
        )

   
    
    def merge_pull_request(
        self,
        number: int,
        merge_method: str = "squash",
    ) -> dict:
        self._validate_pr_number(number)

        if merge_method not in {"merge", "squash", "rebase"}:
            raise GitHubServiceError("Invalid merge method")

        pull_request = self.get_pull_request(number)

        if pull_request.get("state") != "open":
            raise GitHubServiceError("Pull request is not open")

        if not self.validate_pull_request_checks(number):
            raise GitHubServiceError(
                f"Cannot merge PR #{number}: "
                "CI checks are missing, pending, or unsuccessful"
            )

        if not self.validate_pull_request_reviews(number):
            raise GitHubServiceError(
                f"Cannot merge PR #{number}: "
                "required approval review is missing or changes were requested"
            )

        result = self._request(
            "PUT",
            f"pulls/{number}/merge",
            json={
                "merge_method": merge_method,
            },
        )

        if not isinstance(result, dict):
            raise GitHubServiceError("Unexpected merge response")

        if result.get("merged") is not True:
            raise GitHubServiceError(
                result.get("message", "Pull request merge failed")
            )

        return result

    @staticmethod
    def _validate_pr_number(number: int) -> None:
        if (
            not isinstance(number, int)
            or isinstance(number, bool)
            or number <= 0
        ):
            raise GitHubServiceError(
                "Invalid pull request number"
            )
