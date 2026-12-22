
from __future__ import annotations

import re

import httpx

from development_manager.core.secret_masker import mask_secrets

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

    def _validated_token(self) -> str:
        token = self.config.token

        if (
            not isinstance(token, str)
            or not token
            or any(
                not 33 <= ord(char) <= 126
                for char in token
            )
        ):
            raise GitHubServiceError(
                "GitHub token is missing or invalid"
            )

        return token

    def _build_url(self, endpoint: str) -> str:
        owner = self.config.owner
        repository = self.config.repository

        if (
            not isinstance(owner, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", owner)
        ):
            raise GitHubServiceError("Invalid repository owner")

        if (
            not isinstance(repository, str)
            or repository in {".", ".."}
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", repository)
        ):
            raise GitHubServiceError("Invalid repository name")

        return f"{self.API_URL}/repos/{owner}/{repository}/{endpoint}"

    def _headers(
        self,
        accept: str = "application/vnd.github+json",
    ) -> dict[str, str]:
        token = self._validated_token()

        return {
            "Accept": accept,
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    @staticmethod
    def _safe_error(message: object, token: str) -> str:
        if not isinstance(message, str):
            return "GitHub API error"

        try:
            if token:
                message = message.replace(token, "***")

            return mask_secrets(message)[:500]

        except Exception:
            return "GitHub API error"

    def _request(
        self,
        method: str,
        endpoint: str,
        *,
        json: dict | None = None,
        accept: str = "application/vnd.github+json",
    ) -> dict | list:
        url = self._build_url(endpoint)
        headers = self._headers(accept)
        token = headers["Authorization"].removeprefix("Bearer ")

        try:
            response = httpx.request(
                method,
                url,
                headers=headers,
                json=json,
                timeout=self.timeout,
            )

        except httpx.TimeoutException:
            raise GitHubServiceError(
                "GitHub API request timed out"
            ) from None

        except httpx.HTTPError:
            raise GitHubServiceError(
                "GitHub API connection failed"
            ) from None

        if not 200 <= response.status_code < 300:
            message = "GitHub API error"

            try:
                payload = response.json()

                if isinstance(payload, dict):
                    message = self._safe_error(
                        payload.get("message"),
                        token,
                    )

            except ValueError:
                pass

            raise GitHubServiceError(
                f"GitHub API returned {response.status_code}: {message}"
            )

        if not response.content:
            return {}

        try:
            result = response.json()

        except ValueError:
            raise GitHubServiceError(
                "GitHub API returned invalid JSON"
            ) from None

        if not isinstance(result, (dict, list)):
            raise GitHubServiceError(
                "Unexpected GitHub API response"
            )

        return result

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
        if not isinstance(state, str) or state not in {"open", "closed", "all"}:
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

        url = self._build_url(f"pulls/{number}")

        try:
            response = httpx.get(
                url,
                headers=self._headers(
                    "application/vnd.github.diff"
                ),
                timeout=self.timeout,
            )

        except httpx.TimeoutException:
            raise GitHubServiceError(
                "GitHub API request timed out"
            ) from None

        except httpx.HTTPError:
            raise GitHubServiceError(
                "GitHub API connection failed"
            ) from None

        if not 200 <= response.status_code < 300:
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

    @staticmethod
    def _extract_head_sha(pull_request: dict) -> str:
        head = pull_request.get("head")

        if not isinstance(head, dict):
            raise GitHubServiceError(
                "Invalid pull request head"
            )

        sha = head.get("sha")

        if (
            not isinstance(sha, str)
            or not re.fullmatch(r"[a-fA-F0-9]{40}", sha)
        ):
            raise GitHubServiceError(
                "Invalid or missing pull request head SHA"
            )

        return sha

    def get_pull_request_checks(
        self,
        number: int,
        *,
        expected_sha: str | None = None,
    ) -> dict:
        self._validate_pr_number(number)

        pull_request = self.get_pull_request(number)
        sha = self._extract_head_sha(pull_request)

        if expected_sha is not None and sha != expected_sha:
            raise GitHubServiceError(
                "Pull request head SHA has changed"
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

    def validate_pull_request_checks(
        self,
        number: int,
        *,
        expected_sha: str | None = None,
    ) -> bool:
        if expected_sha is None:
            checks = self.get_pull_request_checks(number)
        else:
            checks = self.get_pull_request_checks(
                number,
                expected_sha=expected_sha,
            )

        total_count = checks.get("total_count", 0)
        check_runs = checks.get("check_runs", [])

        if type(total_count) is not int or total_count <= 0:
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
    def validate_pull_request_reviews(
        self,
        number: int,
        *,
        expected_sha: str | None = None,
    ) -> bool:
        if expected_sha is not None and (
            not isinstance(expected_sha, str)
            or not re.fullmatch(r"[a-fA-F0-9]{40}", expected_sha)
        ):
            return False

        reviews = self.get_pull_request_reviews(number)

        if (
            not isinstance(reviews, list)
            or not reviews
            or len(reviews) >= 100
        ):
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

            if (
                not isinstance(login, str)
                or not login.strip()
                or login != login.strip()
            ):
                return False

            if not isinstance(state, str):
                return False

            if state in {"COMMENTED", "PENDING"}:
                continue

            if state not in {
                "APPROVED",
                "CHANGES_REQUESTED",
                "DISMISSED",
            }:
                return False

            latest_reviews[login.casefold()] = (
                state,
                review.get("commit_id"),
            )

        if any(
            state == "CHANGES_REQUESTED"
            for state, sha in latest_reviews.values()
        ):
            return False

        return any(
            state == "APPROVED"
            and (
                expected_sha is None
                or sha == expected_sha
            )
            for state, sha in latest_reviews.values()
        )

    def merge_pull_request(
        self,
        number: int,
        merge_method: str = "squash",
        *,
        expected_sha: str | None = None,
    ) -> dict:
        self._validate_pr_number(number)

        if (
            not isinstance(merge_method, str)
            or merge_method not in {"merge", "squash", "rebase"}
        ):
            raise GitHubServiceError("Invalid merge method")

        pull_request = self.get_pull_request(number)

        if pull_request.get("state") != "open":
            raise GitHubServiceError("Pull request is not open")

        sha = self._extract_head_sha(pull_request)

        if expected_sha is not None and sha != expected_sha:
            raise GitHubServiceError(
                "Pull request head SHA has changed"
            )

        if not self.validate_pull_request_checks(
            number,
            expected_sha=sha,
        ):
            raise GitHubServiceError(
                f"Cannot merge PR #{number}: "
                "CI checks are missing, pending, or unsuccessful"
            )

        if not self.validate_pull_request_reviews(
            number,
            expected_sha=sha,
        ):
            raise GitHubServiceError(
                f"Cannot merge PR #{number}: "
                "required approval review is missing or changes were requested"
            )

        result = self._request(
            "PUT",
            f"pulls/{number}/merge",
            json={
                "merge_method": merge_method,
                "sha": sha,
            },
        )

        if not isinstance(result, dict):
            raise GitHubServiceError("Unexpected merge response")

        if result.get("merged") is not True:
            raise GitHubServiceError(
                self._safe_error(
                    result.get("message", "Pull request merge failed"),
                    self.config.token,
                )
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
