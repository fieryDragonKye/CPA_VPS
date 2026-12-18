import json
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

from server import API, Keeper, Store, make_handler, normalize


def event(**overrides):
    return {"timestamp": datetime.now(timezone.utc).isoformat(), "model": "test-model",
            "provider": "codex", "source": "sk-THISISATESTSECRETNEVERPERSIST",
            "api_key": "sk-ANOTHERTESTCLIENTSECRET", "request_id": "unit-test-1",
            "tokens": {"input_tokens": 1000, "output_tokens": 500,
                       "reasoning_tokens": 200, "cached_tokens": 400}, **overrides}


class StoreTests(unittest.TestCase):
    def test_calendar_and_page_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "usage.sqlite")
            with store.connect() as db:
                db.executemany("INSERT INTO events(id,timestamp,model,failed) VALUES (?,?,?,0)",
                               [(str(n), f"2020-01-0{1+n//1000}T16:00:00.000+00:00", "test")
                                for n in range(3000)])
            self.assertEqual(store.prune(), 0)
            q = dict(range="custom", start="2020-01-02T00:00:00+08:00", end="2020-01-03T00:00:00+08:00")
            self.assertEqual(store.summary(q)["requests"], 1000)
            self.assertEqual(len(store.events(q, export=True)["rows"]), 1000)
            self.assertEqual(store.events(q)["page_size"], 25)
            with self.assertRaises(ValueError):
                store.where(dict(q, end=q["start"]))
            with self.assertRaises(ValueError):
                store.where(dict(q, end="2023-01-01T00:00:00Z"))
            self.assertEqual(store.prune(1), 2000)
            self.assertEqual(store.events(q)["total"], 0)
            with store.connect() as db:
                pages, free, size = [db.execute("PRAGMA "+p).fetchone()[0]
                                     for p in ("page_count", "freelist_count", "page_size")]
            self.assertGreater(free, 0)
            self.assertEqual(store.prune((pages-free)*size), 0)
            self.assertEqual(store.summary(q)["stored_records"], 1000)

    def test_ttft_validation_and_stable_identity(self):
        baseline = normalize(event())
        for value in (None, 0, -1, True, "unknown", float("nan"), float("inf"), 10**500):
            item = normalize(event(timestamp=baseline["timestamp"], ttft_ms=value))
            self.assertIsNone(item["ttft_ms"])
            self.assertEqual(item["id"], baseline["id"])
        valid = normalize(event(timestamp=baseline["timestamp"], ttft_ms=1250))
        self.assertEqual(valid["ttft_ms"], 1250)
        self.assertEqual(valid["id"], baseline["id"])
        self.store.ingest([event(ttft_ms=1250)])
        self.assertEqual(self.store.events({})["rows"][0]["ttft_ms"], 1250)

    def test_legacy_database_migrates_without_rewriting_history(self):
        legacy = Path(self.temp.name) / "legacy.sqlite"
        with sqlite3.connect(legacy) as db:
            db.execute("""CREATE TABLE events (
                id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, model TEXT, alias TEXT,
                provider TEXT, source TEXT, client TEXT, failed INTEGER, latency_ms INTEGER,
                input_tokens INTEGER, output_tokens INTEGER, reasoning_tokens INTEGER,
                cached_tokens INTEGER, endpoint TEXT, total_tokens INTEGER)""")
            db.execute("INSERT INTO events(id,timestamp,model,total_tokens) VALUES(?,?,?,?)",
                       ("legacy-id", datetime.now(timezone.utc).isoformat(), "legacy-model", 42))
        db.close()
        for _ in range(2):
            migrated = Store(legacy)
            row = migrated.events({})["rows"][0]
            self.assertIsNone(row["ttft_ms"])
            self.assertIsNone(row["failure_reason"])
            self.assertIsNone(row["failure_status"])
            self.assertEqual(row["total_tokens"], 42)
            self.assertEqual(migrated.summary({})["stored_records"], 1)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "usage.sqlite")

    def tearDown(self):
        self.temp.cleanup()

    def test_sensitive_fields_are_dropped(self):
        original = event(response_headers={"Authorization": "Bearer private-test-token"}, prompt="PRIVATE PROMPT")
        normalized = normalize(original)
        text = json.dumps(normalized)
        self.assertNotIn("THISISATESTSECRET", text)
        self.assertNotIn("ANOTHERTESTCLIENTSECRET", text)
        self.assertNotIn("PRIVATE PROMPT", text)
        self.assertNotIn("private-test-token", text)
        self.assertEqual(normalized["total_tokens"], 1500)
        self.assertNotIn("codexSecretKeyWithoutAnyPrefix", json.dumps(normalize(event(source="codexSecretKeyWithoutAnyPrefix"))))
        self.assertNotIn("password", json.dumps(normalize(event(source="https://user:password@example.test/path?key=secret"))))

    def test_deduplication_and_persistence(self):
        record = event()
        self.assertEqual(self.store.ingest([record, record]), 1)
        reopened = Store(self.store.path)
        self.assertEqual(reopened.summary({})["requests"], 1)

    def test_failure_metadata_is_classified_without_persisting_body_or_changing_identity(self):
        payloads = [
            ({"status_code": 400, "body": '{"error":{"type":"invalid_request_error","message":"No tool call found for function call output with call_id call_private-fixture."}}'}, "toolContextMissing", 400),
            ({"status_code": 400, "body": '{"error":{"type":"invalid_request_error","message":"private-fixture"}}'}, "invalidRequest", 400),
            ({"status_code": 500, "body": 'Post "https://example.test/?token=private-fixture": stream error: stream ID 1; PROTOCOL_ERROR; received from peer'}, "http2Protocol", 500),
            ({"status_code": 500, "body": "utls: TLS handshake: EOF"}, "tlsEof", 500),
            ({"status_code": 429, "body": '{"error":{"code":"insufficient_quota","message":"private-fixture"}}'}, "quota", 429),
            ({"status_code": 500, "body": "Post request: context canceled"}, "canceled", 500),
            ({"status_code": 429, "body": "private-fixture"}, "rateLimited", 429),
            ({"status_code": 502, "code": "private-fixture", "body": "private-fixture"}, None, 502),
            ({"status_code": True, "code": {}, "body": []}, None, None),
        ]
        for index, (fail, reason, status) in enumerate(payloads):
            with self.subTest(reason=reason):
                failed = event(failed=True, model=f"test-failure-{index}")
                record = {**failed, "fail": fail}
                normalized = normalize(record, failure_tracking_since=self.store.failure_tracking_since)
                self.assertEqual(normalized["id"], normalize(failed)["id"])
                self.assertNotIn("private-fixture", json.dumps(normalized))
                self.assertEqual(self.store.ingest([record, failed]), 1)
                row = self.store.events({"model": failed["model"]})["rows"][0]
                self.assertEqual(row["failure_reason"], reason)
                self.assertEqual(row["failure_status"], status)
                self.assertNotIn("private-fixture", json.dumps(row))
        successful = normalize(
            event(fail={"code": "rate_limit_exceeded", "status_code": 429}),
            failure_tracking_since=self.store.failure_tracking_since,
        )
        self.assertIsNone(successful["failure_reason"])
        self.assertIsNone(successful["failure_status"])

    def test_late_events_before_failure_tracking_have_no_failure_reason(self):
        activation = self.store.failure_tracking_since
        old = datetime.fromtimestamp(datetime.fromisoformat(activation).timestamp() - 60, timezone.utc)
        fail = {"code": "rate_limit_exceeded", "status_code": 429}
        reopened = Store(self.store.path)
        self.assertEqual(reopened.failure_tracking_since, activation)
        reopened.ingest([
            event(timestamp=old.isoformat(), model="before", failed=True, fail=fail),
            event(timestamp=activation, model="after", failed=True, fail=fail),
        ])
        rows = {row["model"]: row for row in reopened.events({})["rows"]}
        self.assertIsNone(rows["before"]["failure_reason"])
        self.assertIsNone(rows["before"]["failure_status"])
        self.assertEqual(rows["after"]["failure_reason"], "rateLimited")
        self.assertEqual(rows["after"]["failure_status"], 429)

    def test_filters_and_reasoning_not_double_billed(self):
        self.store.ingest([event(), event(model="other", failed=True, request_id="other-id")])
        self.store.save_price({"model": "test-model", "input": 10, "output": 20, "cache": 2})
        summary = self.store.summary({"model": "test-model"})
        self.assertEqual(summary["total_tokens"], 1500)
        self.assertAlmostEqual(summary["estimated_cost"], (600*10+500*20+400*2)/1e6)
        self.assertEqual(self.store.summary({"result": "failed"})["requests"], 1)
        self.assertIsNone(self.store.summary({"model": "other"})["estimated_cost"])
        self.assertEqual(self.store.summary({"model": "x' OR 1=1 --"})["requests"], 0)

    def test_invalid_events_and_prices(self):
        self.assertIsNone(normalize({"timestamp": "not a timestamp"}))
        self.assertIsNone(normalize(event(timestamp="2026-01-01")))
        for value in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                self.store.save_price({"model": "test", "input": value, "output": 1, "cache": 1})


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        page = root / "index.html"
        page.write_text("test page")
        self.store = Store(root / "test.sqlite")
        self.store.ingest([event()])
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Keeper(self.store, "test-key", "http://127.0.0.1:1"), page))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:" + str(self.server.server_port)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, route, headers=None):
        req = urllib.request.Request(self.url + route, headers=headers or {})
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req)

    def test_unauthenticated_access_denied(self):
        with self.assertRaises(urllib.error.HTTPError) as result:
            self.request(API + "summary")
        self.assertEqual(result.exception.code, 401)

    def test_read_only_security_snapshot(self):
        from unittest.mock import patch
        path = Path(self.temp.name) / "summary.json"
        route = API + "security"
        headers = {"Authorization": "Bearer test-key"}
        with patch("server.SECURITY_SUMMARY", path):
            with self.assertRaises(urllib.error.HTTPError) as denied:
                self.request(route)
            self.assertEqual(denied.exception.code, 401)
            with self.assertRaises(urllib.error.HTTPError) as offline:
                self.request(route, headers)
            self.assertEqual(offline.exception.code, 503)
            path.write_text('{"version":1,"generated":123}')
            with self.request(route, headers) as response:
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertEqual(json.load(response)["generated"], 123)

    def test_cross_origin_access_denied(self):
        with self.assertRaises(urllib.error.HTTPError) as result:
            self.request(API + "summary", {"Authorization": "Bearer test-key", "Origin": "https://untrusted.invalid"})
        self.assertEqual(result.exception.code, 403)

    def test_authenticated_summary_and_csv(self):
        headers = {"Authorization": "Bearer test-key"}
        with self.request(API + "summary", headers) as response:
            self.assertEqual(json.load(response)["requests"], 1)
        with self.request(API + "export", headers) as response:
            content = response.read().decode("utf-8-sig")
            self.assertIn("ttft_ms", content.splitlines()[0])
            self.assertIn("test-model", content)
            self.assertNotIn("THISISATESTSECRET", content)
            self.assertNotIn("ANOTHERTESTCLIENTSECRET", content)


class CollectorTests(unittest.TestCase):
    def test_http_queue_to_persistent_database(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp) / "collector.sqlite")
            keeper = Keeper(store, "test-key", "http://127.0.0.1:1")
            calls = []
            record = event()

            def transport(path):
                calls.append(path)
                if path.endswith("/config"):
                    return {"observability": {"usage": {"usage-statistics-enabled": True}}}
                keeper.stop.set()
                return [record]

            keeper.request = transport
            keeper.run()
            self.assertTrue(any("/observability/usage/queue" in path for path in calls))
            self.assertEqual(store.summary({})["requests"], 1)
            self.assertEqual(keeper.collected, 1)
            self.assertIsNotNone(keeper.last_collected)

    def test_rejected_management_key_stops_without_retry_storm(self):
        with tempfile.TemporaryDirectory() as temp:
            keeper = Keeper(Store(Path(temp) / "collector.sqlite"), "wrong-key", "http://127.0.0.1:1")
            calls = []

            def denied(path):
                calls.append(path)
                raise urllib.error.HTTPError(path, 401, "unauthorized", {}, None)

            keeper.request = denied
            started = time.monotonic()
            keeper.run()
            self.assertEqual(len(calls), 1)
            self.assertLess(time.monotonic() - started, 1)
            self.assertEqual(keeper.last_error, "http_401")


if __name__ == "__main__":
    unittest.main()
