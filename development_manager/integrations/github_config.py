from dataclasses import dataclass
import os


@dataclass(frozen=True, slots=True)
class GitHubConfig:
    owner: str = "ivan0220-arch"
    repository: str = "jarvis"
    base_branch: str = "main"
    token_env: str = "JARVIS_GITHUB_TOKEN"

    @property
    def token(self) -> str:
        return os.getenv(self.token_env, "")

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repository}"
