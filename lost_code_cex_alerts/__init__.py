"""lost-code-cex-alerts: drop-in Python dependency for centralized exchanges (CEXs).

Read-only watcher for lost-code and codebase-change events in the public GitHub repositories of
CEX-listed tokens. Informational only; not financial or trading advice.

Library entry point::

    from lost_code_cex_alerts import CexCodeWatcher, CallbackStateStore
"""
from .detector import Alert, DetectorConfig, EVENT_TYPES, LOST_CODE_TYPES, CHANGE_TYPES
from .poller import GhCliFetcher, MockFetcher, UrllibFetcher, snapshot_repo
from .registry import load_registry
from .scanner import run_scan
from .store import CallbackStateStore, JsonFileStateStore, MemoryStateStore, StateStore
from .watcher import (CexCodeWatcher, DetectionThresholds, PollResult, RepoFetcher, TokenRepo,
                       get_alert_schema)

__version__ = "0.2.0"
__all__ = [
    "CexCodeWatcher", "TokenRepo", "PollResult", "DetectionThresholds", "RepoFetcher", "get_alert_schema",
    "StateStore", "MemoryStateStore", "JsonFileStateStore", "CallbackStateStore",
    "Alert", "DetectorConfig", "EVENT_TYPES", "LOST_CODE_TYPES", "CHANGE_TYPES",
    "GhCliFetcher", "MockFetcher", "UrllibFetcher", "snapshot_repo", "load_registry", "run_scan",
    "__version__",
]
