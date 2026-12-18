import json
import os
import re
import tempfile
import unittest
from importlib import resources

from helpers import *  # noqa: F401,F403
import lost_code_cex_alerts as lcca
from lost_code_cex_alerts import (CallbackStateStore, CexCodeWatcher, DetectionThresholds,
                                  JsonFileStateStore, MemoryStateStore, PollResult, StateStore,
                                  TokenRepo, get_alert_schema)
from lost_code_cex_alerts.demo import World, files
from lost_code_cex_alerts.watcher import coerce_token

PKG = os.path.dirname(os.path.abspath(lcca.__file__))


def mini_schema_validate(instance, schema, root=None, path="$"):
    """Tiny stdlib validator for the subset of JSON Schema 2020-12 used by alert-schema.json."""
    root = root or schema
    errs = []
    if "$ref" in schema:
        ref = schema["$ref"]
        assert ref.startswith("#/$defs/")
        return mini_schema_validate(instance, root["$defs"][ref.split("/")[-1]], root, path)
    if "oneOf" in schema:
        oks = [not mini_schema_validate(instance, s, root, path) for s in schema["oneOf"]]
        if sum(oks) != 1:
            errs.append("%s: matched %d oneOf branches" % (path, sum(oks)))
        return errs
    if "anyOf" in schema:
        if not any(not mini_schema_validate(instance, s, root, path) for s in schema["anyOf"]):
            errs.append("%s: no anyOf branch matched" % path)
        return errs
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "null": type(None), "integer": int, "boolean": bool}
    if t and not isinstance(instance, types[t]):
        return ["%s: expected %s" % (path, t)]
    if "enum" in schema and instance not in schema["enum"]:
        errs.append("%s: %r not in enum" % (path, instance))
    if "pattern" in schema and isinstance(instance, str) and not re.search(schema["pattern"], instance):
        errs.append("%s: pattern" % path)
    if isinstance(instance, dict):
        for k in schema.get("required", []):
            if k not in instance:
                errs.append("%s: missing %s" % (path, k))
        props = schema.get("properties", {})
        for k, v in instance.items():
            if k in props:
                errs += mini_schema_validate(v, props[k], root, path + "." + k)
            elif schema.get("additionalProperties") is False:
                errs.append("%s: unexpected %s" % (path, k))
            elif isinstance(schema.get("additionalProperties"), dict):
                errs += mini_schema_validate(v, schema["additionalProperties"], root, path + "." + k)
    if isinstance(instance, list) and "items" in schema:
        for i, v in enumerate(instance):
            errs += mini_schema_validate(v, schema["items"], root, "%s[%d]" % (path, i))
    return errs


TOKENS = [{"symbol": "BTC", "name": "Bitcoin", "repo": "demo/bitcoin"},
          TokenRepo("ETH", "demo/geth", "Ether"),
          {"symbol": "SOL", "repo": "demo/agave"},
          {"symbol": "DOGE", "repo": "demo/dogecoin"}]


class StoreTests(unittest.TestCase):
    def test_protocol_conformance(self):
        for s in (MemoryStateStore(), JsonFileStateStore("/tmp/x.json"), CallbackStateStore(lambda: {}, lambda s: None)):
            self.assertIsInstance(s, StateStore)

    def test_memory_store_roundtrip_and_isolation(self):
        s = MemoryStateStore()
        self.assertEqual(s.load(), {})
        data = {"repos": {"a/b": {"x": 1}}}
        s.save(data)
        data["repos"]["a/b"]["x"] = 2
        self.assertEqual(s.load()["repos"]["a/b"]["x"], 1)
        loaded = s.load()
        loaded["repos"].clear()
        self.assertIn("a/b", s.load()["repos"])

    def test_json_file_store_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "sub", "state.json")
            s = JsonFileStateStore(p)
            self.assertEqual(s.load(), {})
            s.save({"repos": {"a/b": {}}, "scans": 1})
            self.assertEqual(s.load()["scans"], 1)
            s.save({"scans": 2})
            self.assertEqual(s.load(), {"scans": 2})
            self.assertEqual([f for f in os.listdir(os.path.dirname(p)) if f.endswith(".tmp")], [])

    def test_json_file_store_rejects_non_object(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "state.json")
            with open(p, "w") as fh:
                fh.write("[1, 2]")
            with self.assertRaises(ValueError):
                JsonFileStateStore(p).load()

    def test_callback_store(self):
        backend = {}
        store = CallbackStateStore(lambda: backend.get("k"), lambda st: backend.__setitem__("k", st))
        self.assertEqual(store.load(), {})
        store.save({"scans": 3})
        self.assertEqual(store.load(), {"scans": 3})

    def test_callback_store_accepts_json_string(self):
        store = CallbackStateStore(lambda: '{"scans": 4}', lambda st: None)
        self.assertEqual(store.load(), {"scans": 4})

    def test_callback_store_requires_callables(self):
        with self.assertRaises(TypeError):
            CallbackStateStore(None, lambda s: None)


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.world = World()

    def watcher(self, **kw):
        kw.setdefault("tokens", TOKENS)
        kw.setdefault("fetcher", self.world.fetcher())
        return CexCodeWatcher(kw.pop("exchange", "my-exchange"), **kw)

    def test_requires_exchange(self):
        with self.assertRaises(ValueError):
            CexCodeWatcher("")

    def test_default_tokens_from_registry(self):
        w = CexCodeWatcher("Coinbase", fetcher=self.world.fetcher())
        self.assertEqual(len(w.tokens), 15)
        self.assertTrue(all("Coinbase" in t.cexs for t in w.tokens))

    def test_default_tokens_for_unknown_exchange_uses_full_registry(self):
        w = CexCodeWatcher("my-exchange", fetcher=self.world.fetcher())
        self.assertEqual(len(w.tokens), 15)
        self.assertTrue(all(t.cexs[-1] == "my-exchange" for t in w.tokens))

    def test_explicit_tokens_accept_mappings_and_tokenrepo(self):
        w = self.watcher()
        self.assertEqual([t.symbol for t in w.tokens], ["BTC", "ETH", "SOL", "DOGE"])
        self.assertEqual(w.tokens[0].cexs, ["my-exchange"])

    def test_token_validation(self):
        with self.assertRaises(ValueError):
            coerce_token({"symbol": "X", "repo": "noslash"})
        with self.assertRaises(ValueError):
            coerce_token({"symbol": "X"})
        with self.assertRaises(TypeError):
            coerce_token("BTC")

    def test_register_and_unregister(self):
        w = self.watcher()
        t = w.register_token("ltc", "demo/litecoin", "Litecoin")
        self.assertEqual((t.symbol, t.name), ("LTC", "Litecoin"))
        self.assertIn("LTC", [x.symbol for x in w.tokens])
        w.register_token("LTC", "demo/litecoin-fork")  # replace
        self.assertEqual([x.repo for x in w.tokens if x.symbol == "LTC"], ["demo/litecoin-fork"])
        self.assertTrue(w.unregister_token("ltc"))
        self.assertFalse(w.unregister_token("LTC"))
        self.assertNotIn("LTC", [x.symbol for x in w.tokens])

    def test_newly_registered_token_is_baselined(self):
        w = self.watcher()
        w.poll("2026-12-01T00:00:00Z")
        w.register_token("AVAX", "demo/avalanchego")
        r = w.poll("2026-12-02T00:00:00Z")
        self.assertEqual(r.alerts, [])
        self.world.repos["demo/avalanchego"]["http"] = 404
        r = w.poll("2026-12-03T00:00:00Z")
        self.assertEqual([(a.symbol, a.event_type) for a in r.alerts], [("AVAX", "REPO_DELETED")])

    def test_unregistered_token_not_polled(self):
        w = self.watcher()
        w.poll("t0")
        w.unregister_token("DOGE")
        self.world.repos["demo/dogecoin"]["http"] = 404
        f = self.world.fetcher()
        w.fetcher = f
        r = w.poll("t1")
        self.assertEqual(r.alerts, [])
        self.assertFalse(any("dogecoin" in c for c in f.calls))

    def test_first_poll_is_baseline(self):
        store = MemoryStateStore()
        w = self.watcher(state_store=store)
        r = w.poll("2026-12-01T00:00:00Z")
        self.assertIsInstance(r, PollResult)
        self.assertTrue(r.baseline)
        self.assertEqual(r.alerts, [])
        self.assertEqual(r.exchange, "my-exchange")
        self.assertEqual(set(r.snapshots), {"demo/bitcoin", "demo/geth", "demo/agave", "demo/dogecoin"})
        self.assertEqual(store.load()["scans"], 1)

    def test_detects_events_and_calls_listeners(self):
        got_a, got_b = [], []
        w = self.watcher(on_alert=got_a.append)
        w.add_listener(got_b.append)
        w.poll("2026-12-01T00:00:00Z")
        self.world.repos["demo/dogecoin"]["http"] = 404
        self.world.move("demo/agave", "fp", files(3, additions=5, deletions=5), status="diverged", behind_by=2)
        w.fetcher = self.world.fetcher()
        r = w.poll("2026-12-02T00:00:00Z")
        kinds = sorted((a.symbol, a.event_type) for a in r.alerts)
        self.assertEqual(kinds, [("DOGE", "REPO_DELETED"), ("SOL", "FORCE_PUSH_ORPHAN")])
        self.assertEqual(got_a, r.alerts)
        self.assertEqual(got_b, r.alerts)
        self.assertEqual(r.listener_errors, [])
        self.assertFalse(r.baseline)

    def test_on_alert_sequence(self):
        a, b = [], []
        w = self.watcher(on_alert=[a.append, b.append])
        self.assertEqual(len(w.listeners), 2)

    def test_listener_error_isolation(self):
        good = []

        def bad(alert):
            raise RuntimeError("boom")

        w = self.watcher(on_alert=[bad, good.append])
        w.poll("t0")
        self.world.repos["demo/dogecoin"]["http"] = 404
        w.fetcher = self.world.fetcher()
        r = w.poll("t1")
        self.assertEqual(len(r.alerts), 1)
        self.assertEqual(good, r.alerts)
        self.assertEqual(len(r.listener_errors), 1)
        self.assertIn("boom", r.listener_errors[0]["error"])

    def test_add_listener_requires_callable(self):
        with self.assertRaises(TypeError):
            self.watcher().add_listener(42)

    def test_remove_listener(self):
        w = self.watcher()
        cb = w.add_listener(lambda a: None)
        self.assertTrue(w.remove_listener(cb))
        self.assertFalse(w.remove_listener(cb))

    def test_transient_error_does_not_overwrite_state(self):
        store = MemoryStateStore()
        w = self.watcher(state_store=store)
        w.poll("t0")
        before = store.load()["repos"]["demo/bitcoin"]
        self.world.repos["demo/bitcoin"]["http"] = 503
        w.fetcher = self.world.fetcher()
        r = w.poll("t1")
        self.assertEqual(len(r.errors), 1)
        self.assertEqual(r.errors[0]["symbol"], "BTC")
        self.assertEqual(r.alerts, [])
        self.assertEqual(store.load()["repos"]["demo/bitcoin"], before)
        self.world.repos["demo/bitcoin"]["http"] = 200
        w.fetcher = self.world.fetcher()
        self.assertEqual(w.poll("t2").alerts, [])

    def test_state_shared_across_watcher_instances(self):
        backend = {}
        mk = lambda: CallbackStateStore(lambda: json.dumps(backend["s"]) if "s" in backend else None,
                                        lambda st: backend.__setitem__("s", st))
        CexCodeWatcher("ex", TOKENS, state_store=mk(), fetcher=self.world.fetcher()).poll("t0")
        self.world.repos["demo/geth"]["release"] = "v3.0.0"
        r = CexCodeWatcher("ex", TOKENS, state_store=mk(), fetcher=self.world.fetcher()).poll("t1")
        self.assertEqual([(a.symbol, a.event_type) for a in r.alerts], [("ETH", "RELEASE_PUBLISHED")])

    def test_json_file_store_with_watcher(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "state.json")
            w = self.watcher(state_store=JsonFileStateStore(p))
            w.poll("t0")
            self.world.repos["demo/bitcoin"]["archived"] = True
            w2 = self.watcher(state_store=JsonFileStateStore(p), fetcher=self.world.fetcher())
            r = w2.poll("t1")
            self.assertEqual([a.event_type for a in r.alerts], ["REPO_ARCHIVED"])

    def test_thresholds(self):
        w = self.watcher(thresholds=DetectionThresholds(large_diff_min_changes=10, large_diff_min_files=1000))
        w.poll("t0")
        self.world.move("demo/bitcoin", "c", files(2, additions=20, deletions=5))
        w.fetcher = self.world.fetcher()
        self.assertIn("LARGE_DIFF", [a.event_type for a in w.poll("t1").alerts])

    def test_now_accepts_datetime(self):
        from datetime import datetime, timezone
        r = self.watcher().poll(datetime(2026, 12, 1, 5, 0, tzinfo=timezone.utc))
        self.assertEqual(r.checked_at, "2026-12-01T05:00:00Z")

    def test_alerts_to_user_notifications(self):
        w = self.watcher(exchange="ExampleExchange")
        w.poll("t0")
        self.world.repos["demo/dogecoin"]["http"] = 451
        self.world.move("demo/bitcoin", "n", files(2, additions=3, deletions=1))
        w.fetcher = self.world.fetcher()
        r = w.poll("t1")
        notes = w.alerts_to_user_notifications(r.alerts)
        self.assertEqual(len(notes), len(r.alerts))
        for n in notes:
            self.assertEqual(set(n), {"title", "body", "severity", "token", "exchange", "event_type",
                                      "repo_url", "commit_url", "disclaimer"})
            self.assertEqual(n["exchange"], "ExampleExchange")
            self.assertIn("Informational only", n["disclaimer"])
            self.assertTrue(n["repo_url"].startswith("https://github.com/"))
        by_token = {n["token"]: n for n in notes}
        self.assertIsNone(by_token["DOGE"]["commit_url"])
        self.assertIn("/commit/", by_token["BTC"]["commit_url"])
        # dicts work too
        self.assertEqual(w.alerts_to_user_notifications([a.to_dict() for a in r.alerts]), notes)

    def test_poll_result_to_dict_json_serialisable(self):
        r = self.watcher().poll("t0")
        json.dumps(r.to_dict())


class SchemaAndPackagingTests(unittest.TestCase):
    def test_schema_is_draft_2020_12(self):
        s = get_alert_schema()
        self.assertEqual(s["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertIn("alert", s["$defs"])
        self.assertIn("user_notification", s["$defs"])

    def test_demo_alerts_and_notifications_match_schema(self):
        world = World()
        w = CexCodeWatcher("ex", TOKENS, fetcher=world.fetcher())
        w.poll("t0")
        world.repos["demo/dogecoin"]["http"] = 404
        world.repos["demo/geth"]["release"] = "v2"
        world.move("demo/agave", "fp", files(3, deletions=900), status="diverged", behind_by=1)
        del world.repos["demo/bitcoin"]["branches"]["feature/x"]
        w.fetcher = world.fetcher()
        r = w.poll("t1")
        self.assertGreaterEqual(len(r.alerts), 4)
        schema = get_alert_schema()
        for a in r.alerts:
            self.assertEqual(mini_schema_validate(a.to_dict(), {"$ref": "#/$defs/alert"}, schema), [])
        for n in w.alerts_to_user_notifications(r.alerts):
            self.assertEqual(mini_schema_validate(n, {"$ref": "#/$defs/user_notification"}, schema), [])
        bad = r.alerts[0].to_dict()
        bad["severity"] = "SEVERE"
        self.assertTrue(mini_schema_validate(bad, {"$ref": "#/$defs/alert"}, schema))

    def test_schema_enums_match_code(self):
        s = get_alert_schema()
        self.assertEqual(set(s["$defs"]["alert"]["properties"]["event_type"]["enum"]), set(lcca.EVENT_TYPES))

    def test_package_data_present(self):
        for name in ("py.typed", "alert-schema.json", "registry.json"):
            self.assertTrue(os.path.isfile(os.path.join(PKG, name)), name)
            self.assertTrue(resources.files("lost_code_cex_alerts").joinpath(name).is_file(), name)

    def test_pyproject_includes_package_data(self):
        root = os.path.dirname(PKG)
        with open(os.path.join(root, "pyproject.toml")) as fh:
            text = fh.read()
        for name in ("py.typed", "alert-schema.json", "registry.json"):
            self.assertIn('"%s"' % name, text)

    def test_public_api_exports(self):
        for name in ("CexCodeWatcher", "TokenRepo", "PollResult", "DetectionThresholds", "RepoFetcher",
                     "get_alert_schema", "StateStore", "MemoryStateStore", "JsonFileStateStore",
                     "CallbackStateStore"):
            self.assertIn(name, lcca.__all__)
            self.assertTrue(hasattr(lcca, name))


if __name__ == "__main__":
    unittest.main()
