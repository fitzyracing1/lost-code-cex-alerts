"""Embeddable watcher for exchange backends.

``CexCodeWatcher`` polls the public GitHub repositories of an exchange's listed tokens
(read-only GET requests), compares each snapshot with the state kept in a ``StateStore``,
and calls the exchange's ``on_alert`` listeners for every new alert.

Informational only: alerts are factual observations of public repositories, not financial
or trading advice.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Protocol, Sequence, Union, runtime_checkable

from . import registry as reg
from .detector import Alert, DetectorConfig, compare_snapshots, sort_alerts
from .notifiers import DISCLAIMER
from .poller import ERROR, UrllibFetcher, poll_all
from .scanner import STATE_VERSION
from .store import MemoryStateStore, StateStore

_SLUG = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ALERT_SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alert-schema.json")

Listener = Callable[[Alert], Any]


@runtime_checkable
class RepoFetcher(Protocol):
    """Read-only fetcher: ``get(path)`` returns ``(http_status, json_data, headers)``."""

    def get(self, path: str) -> Any:
        ...


@dataclass
class TokenRepo:
    """A listed token and the public GitHub repository that holds its main source code."""

    symbol: str
    repo: str
    name: Optional[str] = None
    cexs: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.symbol = str(self.symbol).strip().upper()
        self.repo = str(self.repo).strip().strip("/")
        if not self.symbol:
            raise ValueError("token symbol must not be empty")
        if not _SLUG.match(self.repo):
            raise ValueError("repo must be an 'owner/name' GitHub slug, got %r" % (self.repo,))
        if not self.name:
            self.name = self.symbol
        self.cexs = [str(c) for c in (self.cexs or [])]

    def to_dict(self) -> Dict[str, Any]:
        return {"symbol": self.symbol, "name": self.name, "repo": self.repo, "cexs": list(self.cexs)}


TokenLike = Union[TokenRepo, Mapping[str, Any]]


def coerce_token(token: TokenLike, exchange: Optional[str] = None) -> TokenRepo:
    if isinstance(token, TokenRepo):
        t = TokenRepo(token.symbol, token.repo, token.name, list(token.cexs))
    elif isinstance(token, Mapping):
        if "symbol" not in token or "repo" not in token:
            raise ValueError("token mapping needs 'symbol' and 'repo': %r" % (dict(token),))
        t = TokenRepo(token["symbol"], token["repo"], token.get("name"), list(token.get("cexs") or []))
    else:
        raise TypeError("token must be a TokenRepo or a mapping, got %r" % (type(token).__name__,))
    if exchange and exchange not in t.cexs:
        t.cexs.append(exchange)
    return t


@dataclass
class DetectionThresholds:
    """Thresholds for MASS_DELETION and LARGE_DIFF (same defaults as the CLI)."""

    mass_min_deletions: int = 500
    mass_min_deleted_files: int = 20
    large_diff_min_changes: int = 1000
    large_diff_min_files: int = 50

    def to_config(self) -> DetectorConfig:
        return DetectorConfig(**asdict(self))


@dataclass
class PollResult:
    exchange: str
    checked_at: str
    alerts: List[Alert]
    errors: List[Dict[str, Any]]
    snapshots: Dict[str, Dict[str, Any]]
    baseline: bool = False
    listener_errors: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "exchange": self.exchange,
            "checked_at": self.checked_at,
            "baseline": self.baseline,
            "alerts": [a.to_dict() for a in self.alerts],
            "errors": list(self.errors),
            "listener_errors": list(self.listener_errors),
            "snapshots": self.snapshots,
        }


def _now_iso(now: Any) -> str:
    if now is None:
        dt = datetime.now(timezone.utc)
    elif isinstance(now, datetime):
        dt = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    elif isinstance(now, (int, float)):
        dt = datetime.fromtimestamp(now, tz=timezone.utc)
    else:
        return str(now)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def get_alert_schema() -> Dict[str, Any]:
    """Return the bundled JSON Schema (draft 2020-12) for alerts and user notifications."""
    with open(ALERT_SCHEMA_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


class CexCodeWatcher:
    """Drop-in watcher an exchange can embed in its backend or notification pipeline."""

    def __init__(self,
                 exchange: str,
                 tokens: Optional[Sequence[TokenLike]] = None,
                 state_store: Optional[StateStore] = None,
                 on_alert: Optional[Union[Listener, Sequence[Listener]]] = None,
                 fetcher: Optional[RepoFetcher] = None,
                 thresholds: Optional[Union[DetectionThresholds, DetectorConfig]] = None) -> None:
        if not exchange or not str(exchange).strip():
            raise ValueError("exchange name is required")
        self.exchange = str(exchange).strip()
        self.state_store: StateStore = state_store if state_store is not None else MemoryStateStore()
        self.fetcher: RepoFetcher = fetcher if fetcher is not None else UrllibFetcher()
        if isinstance(thresholds, DetectorConfig):
            self.config = thresholds
        elif thresholds is None:
            self.config = DetectorConfig()
        else:
            self.config = thresholds.to_config()
        self._tokens: Dict[str, TokenRepo] = {}
        self._listeners: List[Listener] = []

        if tokens is None:
            registry = reg.load_registry()
            entries = registry["tokens"]
            known = {c.lower() for t in entries for c in t.get("cexs", [])}
            if self.exchange.lower() in known:
                entries = [t for t in entries if self.exchange.lower() in {c.lower() for c in t["cexs"]}]
            for t in entries:
                tok = coerce_token(t, self.exchange)
                self._tokens[tok.symbol] = tok
        else:
            for t in tokens:
                tok = coerce_token(t, self.exchange)
                self._tokens[tok.symbol] = tok

        if on_alert is not None:
            if callable(on_alert):
                self.add_listener(on_alert)
            else:
                for cb in on_alert:
                    self.add_listener(cb)

    # --- token registry ---------------------------------------------------------------
    @property
    def tokens(self) -> List[TokenRepo]:
        return list(self._tokens.values())

    def register_token(self, symbol: str, repo: str, name: Optional[str] = None,
                       cexs: Optional[Iterable[str]] = None) -> TokenRepo:
        """Add (or replace) a listed token. Its repository is baselined on the next poll."""
        tok = coerce_token({"symbol": symbol, "repo": repo, "name": name, "cexs": list(cexs or [])},
                           self.exchange)
        self._tokens[tok.symbol] = tok
        return tok

    def unregister_token(self, symbol: str) -> bool:
        """Remove a delisted token. Returns True if it was registered."""
        return self._tokens.pop(str(symbol).strip().upper(), None) is not None

    # --- listeners --------------------------------------------------------------------
    @property
    def listeners(self) -> List[Listener]:
        return list(self._listeners)

    def add_listener(self, callback: Listener) -> Listener:
        if not callable(callback):
            raise TypeError("alert listener must be callable")
        self._listeners.append(callback)
        return callback

    def remove_listener(self, callback: Listener) -> bool:
        if callback in self._listeners:
            self._listeners.remove(callback)
            return True
        return False

    # --- polling ----------------------------------------------------------------------
    def poll(self, now: Any = None) -> PollResult:
        """Run one read-only poll cycle. The first poll with empty state is a baseline."""
        checked_at = _now_iso(now)
        previous = self.state_store.load() or {}
        prev_repos: Dict[str, Any] = dict(previous.get("repos", {}) or {})
        baseline = not prev_repos

        tokens = list(self._tokens.values())
        by_repo = {t.repo.lower(): t for t in tokens}
        snaps = poll_all(self.fetcher, [t.repo for t in tokens], {"repos": prev_repos}, checked_at)

        new_repos = dict(prev_repos)
        alerts: List[Alert] = []
        errors: List[Dict[str, Any]] = []
        for t in tokens:
            snap = snaps[t.repo]
            key = t.repo.lower()
            if snap.get("status") == ERROR:
                errors.append({"symbol": t.symbol, "repo": t.repo, "http_status": snap.get("http_status"),
                               "error": snap.get("error", "")})
                continue  # keep the previous snapshot untouched
            old = prev_repos.get(key)
            if not baseline and old is not None:
                alerts.extend(compare_snapshots(old, snap, by_repo[key].to_dict(), self.config))
            new_repos[key] = snap

        alerts = sort_alerts(alerts)
        new_state = {
            "version": STATE_VERSION,
            "updated_at": checked_at,
            "scans": int(previous.get("scans", 0) or 0) + 1,
            "exchange": self.exchange,
            "repos": new_repos,
        }
        self.state_store.save(new_state)

        listener_errors: List[Dict[str, Any]] = []
        for alert in alerts:
            for cb in list(self._listeners):
                try:
                    cb(alert)
                except Exception as exc:  # isolate listener failures from the poll cycle
                    listener_errors.append({"alert_id": alert.id, "listener": getattr(cb, "__name__", repr(cb)),
                                            "error": "%s: %s" % (type(exc).__name__, exc)})

        return PollResult(exchange=self.exchange, checked_at=checked_at, alerts=alerts, errors=errors,
                          snapshots=snaps, baseline=baseline, listener_errors=listener_errors)

    # --- user notifications -----------------------------------------------------------
    def alerts_to_user_notifications(self, alerts: Iterable[Union[Alert, Mapping[str, Any]]]) -> List[Dict[str, Any]]:
        """Format alerts as exchange-facing user notification payloads."""
        out = []
        for a in alerts:
            d = a.to_dict() if isinstance(a, Alert) else dict(a)
            links = d.get("links") or {}
            commit_url = links.get("commit") or links.get("compare") or links.get("previous_commit") \
                or links.get("release") or None
            out.append({
                "title": "[%s] %s: %s" % (d["severity"], d["symbol"], d["event_type"].replace("_", " ").capitalize()),
                "body": d["summary"],
                "severity": d["severity"],
                "token": d["symbol"],
                "exchange": self.exchange,
                "event_type": d["event_type"],
                "repo_url": links.get("repo") or "https://github.com/%s" % d["repo"],
                "commit_url": commit_url,
                "disclaimer": DISCLAIMER,
            })
        return out
