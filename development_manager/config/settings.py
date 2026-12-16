from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True, slots=True)
class Settings:
    app_name: str = "JARVIS Development Manager"
    version: str = "0.1.0"
    environment: str = "development"
    log_level: str = "INFO"

    data_dir: Path = PROJECT_ROOT / "development_manager" / "storage" / "data"
    database_path: Path = (
        PROJECT_ROOT
        / "development_manager"
        / "storage"
        / "data"
        / "development_manager.db"
    )

    max_parallel_agents: int = 2
    task_timeout_seconds: int = 1800

    @classmethod
    def from_env(cls) -> Settings:
        defaults = cls()

        settings = cls(
            app_name=os.getenv("DM_APP_NAME", defaults.app_name),
            version=os.getenv("DM_VERSION", defaults.version),
            environment=os.getenv("DM_ENVIRONMENT", defaults.environment),
            log_level=os.getenv("DM_LOG_LEVEL", defaults.log_level).upper(),
            data_dir=Path(
                os.getenv("DM_DATA_DIR", str(defaults.data_dir))
            ).expanduser().resolve(),
            database_path=Path(
                os.getenv("DM_DATABASE_PATH", str(defaults.database_path))
            ).expanduser().resolve(),
            max_parallel_agents=int(
                os.getenv(
                    "DM_MAX_PARALLEL_AGENTS",
                    str(defaults.max_parallel_agents),
                )
            ),
            task_timeout_seconds=int(
                os.getenv(
                    "DM_TASK_TIMEOUT_SECONDS",
                    str(defaults.task_timeout_seconds),
                )
            ),
        )

        settings.validate()
        return settings

    def validate(self) -> None:
        if self.max_parallel_agents < 1:
            raise ValueError("max_parallel_agents must be at least 1")

        if self.task_timeout_seconds < 1:
            raise ValueError("task_timeout_seconds must be positive")

        if self.log_level not in {
            "DEBUG",
            "INFO",
            "WARNING",
            "ERROR",
            "CRITICAL",
        }:
            raise ValueError(f"Unsupported log level: {self.log_level}")

        if not self.app_name.strip():
            raise ValueError("app_name cannot be empty")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.from_env()
