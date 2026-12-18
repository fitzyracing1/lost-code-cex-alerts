"""Token-to-CEX-to-repo registry.

Loads the curated registry.json that ships with the package. Pure data; no network.
"""
import json
import os
import re

REGISTRY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "registry.json")
_SLUG = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class RegistryError(ValueError):
    pass


def load_registry(path=None):
    with open(path or REGISTRY_PATH, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    validate_registry(data)
    return data


def validate_registry(data):
    tokens = data.get("tokens")
    if not isinstance(tokens, list) or not tokens:
        raise RegistryError("registry must contain a non-empty 'tokens' list")
    seen_sym, seen_repo = set(), set()
    for t in tokens:
        for key in ("symbol", "name", "repo", "cexs"):
            if key not in t:
                raise RegistryError("token entry missing %r: %r" % (key, t))
        if not _SLUG.match(t["repo"]):
            raise RegistryError("invalid repo slug: %r" % (t["repo"],))
        if not isinstance(t["cexs"], list) or not t["cexs"]:
            raise RegistryError("token %s has no CEX list" % t["symbol"])
        if t["symbol"].upper() in seen_sym:
            raise RegistryError("duplicate symbol %s" % t["symbol"])
        if t["repo"].lower() in seen_repo:
            raise RegistryError("duplicate repo %s" % t["repo"])
        seen_sym.add(t["symbol"].upper())
        seen_repo.add(t["repo"].lower())
    return True


def tokens(registry=None):
    return list((registry or load_registry())["tokens"])


def by_repo(registry=None):
    return {t["repo"].lower(): t for t in tokens(registry)}


def select(registry, symbols=None):
    """Return token entries, optionally filtered by symbol list."""
    allt = tokens(registry)
    if not symbols:
        return allt
    want = {s.strip().upper() for s in symbols if s.strip()}
    known = {t["symbol"].upper() for t in allt}
    missing = sorted(want - known)
    if missing:
        raise RegistryError("unknown token symbol(s): %s" % ", ".join(missing))
    return [t for t in allt if t["symbol"].upper() in want]
