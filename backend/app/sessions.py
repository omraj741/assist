from __future__ import annotations

from dataclasses import dataclass, field
from time import monotonic
from threading import RLock
from typing import Any


SESSION_TTL_SECONDS = 60 * 60
MAX_SESSIONS = 200


@dataclass
class AssistantSession:
    document_store: Any | None = None
    document_names: list[str] = field(default_factory=list)
    csv_store: Any | None = None
    csv_dataframe: Any | None = None
    csv_name: str | None = None
    last_accessed: float = field(default_factory=monotonic)
    lock: Any = field(default_factory=RLock, repr=False, compare=False)


_sessions: dict[str, AssistantSession] = {}
_sessions_lock = RLock()


def get_session(session_id: str) -> AssistantSession:
    with _sessions_lock:
        now = monotonic()
        expired_ids = [
            key
            for key, session in _sessions.items()
            if now - session.last_accessed > SESSION_TTL_SECONDS
        ]
        for key in expired_ids:
            del _sessions[key]

        if session_id not in _sessions:
            if len(_sessions) >= MAX_SESSIONS:
                oldest_id = min(
                    _sessions,
                    key=lambda key: _sessions[key].last_accessed,
                )
                del _sessions[oldest_id]
            _sessions[session_id] = AssistantSession()

        session = _sessions[session_id]
        session.last_accessed = now
        return session


def delete_session(session_id: str) -> None:
    with _sessions_lock:
        _sessions.pop(session_id, None)
