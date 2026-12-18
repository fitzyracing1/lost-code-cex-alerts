"""Pluggable state stores for exchange backends.

A state store persists the watcher's snapshot state (a JSON-serialisable dict) between poll
cycles. Implement ``load()`` and ``save(state)`` to plug in any backend.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
from typing import Any, Callable, Dict, Optional, Protocol, runtime_checkable


@runtime_checkable
class StateStore(Protocol):
    """Anything with ``load() -> dict`` and ``save(state) -> None``."""

    def load(self) -> Dict[str, Any]:
        ...

    def save(self, state: Dict[str, Any]) -> None:
        ...


class MemoryStateStore:
    """In-memory store. Copies on load/save so callers cannot mutate stored state by accident."""

    def __init__(self, initial: Optional[Dict[str, Any]] = None) -> None:
        self._state: Dict[str, Any] = copy.deepcopy(initial) if initial else {}

    def load(self) -> Dict[str, Any]:
        return copy.deepcopy(self._state)

    def save(self, state: Dict[str, Any]) -> None:
        self._state = copy.deepcopy(dict(state))


class JsonFileStateStore:
    """JSON file store with atomic writes (temp file in the same directory + os.replace)."""

    def __init__(self, path: str) -> None:
        self.path = os.fspath(path)

    def load(self) -> Dict[str, Any]:
        if not os.path.exists(self.path):
            return {}
        with open(self.path, "r", encoding="utf-8") as fh:
            text = fh.read()
        if not text.strip():
            return {}
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("state file %s does not contain a JSON object" % self.path)
        return data

    def save(self, state: Dict[str, Any]) -> None:
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".lcca-state-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(state, fh, indent=2, sort_keys=True)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise


class CallbackStateStore:
    """Adapter for an exchange's own storage (Redis, Postgres, DynamoDB, ...).

    ``load_fn()`` must return the stored dict, or None/{} when nothing is stored yet.
    ``save_fn(state)`` persists the dict.
    """

    def __init__(self, load_fn: Callable[[], Optional[Dict[str, Any]]],
                 save_fn: Callable[[Dict[str, Any]], Any]) -> None:
        if not callable(load_fn) or not callable(save_fn):
            raise TypeError("load_fn and save_fn must be callable")
        self.load_fn = load_fn
        self.save_fn = save_fn

    def load(self) -> Dict[str, Any]:
        data = self.load_fn()
        if data is None:
            return {}
        if isinstance(data, (str, bytes)):
            data = json.loads(data)
        if not isinstance(data, dict):
            raise TypeError("load_fn must return a dict, JSON string, or None")
        return dict(data)

    def save(self, state: Dict[str, Any]) -> None:
        self.save_fn(state)
