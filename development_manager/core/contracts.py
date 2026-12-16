from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Protocol, runtime_checkable


class ComponentState(str, Enum):
    CREATED = "created"
    INITIALIZING = "initializing"
    READY = "ready"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ComponentMetadata:
    name: str
    version: str
    description: str = ""


@dataclass(slots=True)
class HealthStatus:
    healthy: bool
    state: ComponentState
    message: str = ""
    checked_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    details: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class Component(Protocol):
    @property
    def metadata(self) -> ComponentMetadata:
        ...

    @property
    def state(self) -> ComponentState:
        ...

    async def initialize(self) -> None:
        ...

    async def start(self) -> None:
        ...

    async def stop(self) -> None:
        ...

    async def health_check(self) -> HealthStatus:
        ...
