from __future__ import annotations

from collections import deque

from development_manager.core.events import Event


class EventHistory:
    def __init__(self, max_size: int = 10000) -> None:
        if max_size < 1:
            raise ValueError("max_size must be greater than zero")

        self._events: deque[Event] = deque(maxlen=max_size)
        self._events_by_id: dict[str, Event] = {}

    def add(self, event: Event) -> None:
        if event.event_id in self._events_by_id:
            raise ValueError(
                f"Duplicate event ID: {event.event_id}"
            )

        if len(self._events) == self._events.maxlen:
            oldest = self._events[0]
            self._events_by_id.pop(oldest.event_id, None)

        self._events.append(event)
        self._events_by_id[event.event_id] = event

    def get(self, event_id: str) -> Event | None:
        return self._events_by_id.get(event_id)

    def get_all(self) -> tuple[Event, ...]:
        return tuple(self._events)

    def get_recent(self, limit: int = 100) -> tuple[Event, ...]:
        if limit < 1:
            raise ValueError("limit must be greater than zero")

        return tuple(list(self._events)[-limit:])

    def get_by_type(self, event_name: str) -> tuple[Event, ...]:
        return tuple(
            event
            for event in self._events
            if event.name == event_name
        )

    @property
    def size(self) -> int:
        return len(self._events)

    def clear(self) -> None:
        self._events.clear()
        self._events_by_id.clear()
