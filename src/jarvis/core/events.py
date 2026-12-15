"""Small, dependency-free event model."""
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any


_IMMUTABLE_LEAVES = (type(None), bool, int, float, complex, str, bytes)


def _freeze(value: Any) -> Any:
    """Copy nested containers and reject mutable/opaque leaves."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze(item) for item in value)
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, _IMMUTABLE_LEAVES):
        return value
    raise TypeError(
        f"unsupported mutable or opaque event payload value: {type(value).__name__}"
    )


@dataclass(frozen=True, slots=True)
class Event:
    """An immutable event envelope shared by core components."""

    name: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("event name must not be empty")
        if self.occurred_at.tzinfo is None:
            raise ValueError("occurred_at must be timezone-aware")
        if not isinstance(self.payload, Mapping):
            raise TypeError("event payload must be a mapping")
        object.__setattr__(self, "payload", _freeze(self.payload))
