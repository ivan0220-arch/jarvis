import re

from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from uuid import uuid4


class ErrorRecordError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ErrorRecord:
    task_id: str
    domain: str
    component: str
    error_code: str
    summary: str = field(repr=False)
    expected: str = field(default="", repr=False)
    observed: str = field(default="", repr=False)
    error_id: str = field(default_factory=lambda: uuid4().hex)
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    def __post_init__(self):
        if (
            type(self.error_id) is not str
            or not re.fullmatch(r"[a-f0-9]{32}", self.error_id)
        ):
            raise ErrorRecordError("Invalid error identity")

        for name in ("domain", "component", "error_code"):
            value = getattr(self, name)
            if type(value) is not str or not re.fullmatch(
                r"[A-Za-z0-9_.-]{1,128}", value
            ):
                raise ErrorRecordError(f"Invalid {name}")

        for name, limit, required in (
            ("task_id", 128, True),
            ("summary", 2048, True),
            ("expected", 4096, False),
            ("observed", 4096, False),
        ):
            value = getattr(self, name)
            if (
                type(value) is not str
                or len(value) > limit
                or (required and not value.strip())
                or (value and not value.isprintable())
            ):
                raise ErrorRecordError(f"Invalid {name}")

        if (
            type(self.created_at) is not datetime
            or self.created_at.utcoffset() != timedelta(0)
        ):
            raise ErrorRecordError("Invalid timestamp")
