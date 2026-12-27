from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import IntEnum, StrEnum
from uuid import uuid4


class DevelopmentTaskPriority(IntEnum):
    LOW = 10
    NORMAL = 20
    HIGH = 30
    URGENT = 40


class DevelopmentTaskState(StrEnum):
    CREATED = "created"
    PLANNED = "planned"
    APPROVED = "approved"
    RUNNING = "running"
    REVIEW_REQUIRED = "review_required"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class DevelopmentTaskError(ValueError):
    pass


State = DevelopmentTaskState


_TRANSITIONS = {
    State.CREATED: {State.PLANNED, State.CANCELLED},
    State.PLANNED: {State.APPROVED, State.CANCELLED},
    State.APPROVED: {State.RUNNING, State.CANCELLED},
    State.RUNNING: {
        State.REVIEW_REQUIRED,
        State.FAILED,
        State.CANCELLED,
    },
    State.REVIEW_REQUIRED: {
        State.COMPLETED,
        State.FAILED,
        State.CANCELLED,
    },
    State.COMPLETED: set(),
    State.FAILED: set(),
    State.CANCELLED: set(),
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class DevelopmentTask:
    title: str
    description: str
    acceptance_criteria: tuple[str, ...]

    task_id: str = field(
        default_factory=lambda: str(uuid4())
    )

    state: DevelopmentTaskState = State.CREATED

    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    reason: str | None = None

    priority: DevelopmentTaskPriority = DevelopmentTaskPriority.NORMAL

    depends_on: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.depends_on, (list, tuple)):
            raise DevelopmentTaskError("Invalid dependencies")

        dependencies = tuple(self.depends_on)

        if any(
            not isinstance(item, str) or not item.strip()
            for item in dependencies
        ):
            raise DevelopmentTaskError("Invalid dependency ID")

        if len(set(dependencies)) != len(dependencies):
            raise DevelopmentTaskError("Duplicate dependencies")

        if self.task_id in dependencies:
            raise DevelopmentTaskError("Task cannot depend on itself")

        object.__setattr__(self, "depends_on", dependencies)

        if not isinstance(self.priority, DevelopmentTaskPriority):
            raise DevelopmentTaskError("Invalid task priority")

        if not isinstance(self.title, str) or not self.title.strip():
            raise DevelopmentTaskError("Title cannot be empty")

        if (
            not isinstance(self.description, str)
            or not self.description.strip()
        ):
            raise DevelopmentTaskError("Description cannot be empty")

        if not isinstance(
            self.acceptance_criteria,
            (list, tuple),
        ):
            raise DevelopmentTaskError(
                "Acceptance criteria must be a sequence"
            )

        if not self.acceptance_criteria:
            raise DevelopmentTaskError(
                "Acceptance criteria are required"
            )

        for criterion in self.acceptance_criteria:
            if (
                not isinstance(criterion, str)
                or not criterion.strip()
            ):
                raise DevelopmentTaskError(
                    "Acceptance criterion cannot be empty"
                )

        object.__setattr__(
            self,
            "title",
            self.title.strip(),
        )

        object.__setattr__(
            self,
            "description",
            self.description.strip(),
        )

        object.__setattr__(
            self,
            "acceptance_criteria",
            tuple(
                item.strip()
                for item in self.acceptance_criteria
            ),
        )

    @property
    def terminal(self) -> bool:
        return not _TRANSITIONS[self.state]

    def transition(
        self,
        next_state: DevelopmentTaskState,
        *,
        reason: str | None = None,
    ) -> DevelopmentTask:

        if not isinstance(next_state, DevelopmentTaskState):
            raise DevelopmentTaskError("Invalid task state")

        if next_state not in _TRANSITIONS[self.state]:
            raise DevelopmentTaskError(
                f"Invalid transition: "
                f"{self.state.value} -> {next_state.value}"
            )

        if next_state == State.FAILED:
            if not isinstance(reason, str) or not reason.strip():
                raise DevelopmentTaskError(
                    "Failure reason is required"
                )

        return replace(
            self,
            state=next_state,
            updated_at=utc_now(),
            reason=reason,
        )
