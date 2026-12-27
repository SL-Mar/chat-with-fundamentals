"""Passive activity trace. Desk answers remain in the original sealed brief."""

from threading import Lock
from datetime import datetime, timezone

_lock = Lock()
_state = {}


def snapshot():
    with _lock:
        return dict(_state)


def start(slot):
    with _lock:
        _state.clear()
        _state.update(slot=slot, events=[])
    event("feeds", "reading")


def event(desk, phase):
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    with _lock:
        if "events" in _state:
            _state["events"] = [*_state["events"], dict(desk=desk, phase=phase, at=now)]


def clear():
    with _lock:
        _state.clear()
