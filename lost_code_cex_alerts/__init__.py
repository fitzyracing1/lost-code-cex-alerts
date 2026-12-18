"""lost-code-cex-alerts: read-only watcher for lost-code and codebase-change events in the public
GitHub repositories of CEX-listed tokens. Informational only; not financial or trading advice.
"""
from .detector import Alert, DetectorConfig, EVENT_TYPES, LOST_CODE_TYPES, CHANGE_TYPES
from .poller import GhCliFetcher, MockFetcher, UrllibFetcher, snapshot_repo
from .registry import load_registry
from .scanner import run_scan

__version__ = "0.1.0"
__all__ = ["Alert", "DetectorConfig", "EVENT_TYPES", "LOST_CODE_TYPES", "CHANGE_TYPES", "GhCliFetcher",
           "MockFetcher", "UrllibFetcher", "snapshot_repo", "load_registry", "run_scan"]
