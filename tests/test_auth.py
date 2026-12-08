"""Tests for ToolGate API keys (guard/auth.py). Stdlib unittest only — run:
  python3 -m unittest discover -s tests -v
No server, no SIE, no network.
"""
import json
import tempfile
import unittest
from pathlib import Path

from guard.auth import KeyStore, RateLimiter


class TestKeyStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "api_keys.json"
        self.store = KeyStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_returns_key_once_and_verifies(self):
        record, plaintext = self.store.create("acme", "starter")
        self.assertTrue(plaintext.startswith("tg_live_"))
        self.assertIsNotNone(self.store.verify(plaintext))
        self.assertEqual(self.store.verify(plaintext).id, record.id)

    def test_demo_key_prefix(self):
        _, plaintext = self.store.create("demo-user", "demo", demo=True)
        self.assertTrue(plaintext.startswith("tg_demo_"))

    def test_plaintext_never_stored(self):
        _, plaintext = self.store.create("acme", "starter")
        raw = self.path.read_text()
        self.assertNotIn(plaintext, raw)
        self.assertNotIn(plaintext[8:], raw)  # not even the secret part
        data = json.loads(raw)
        self.assertIn("key_hash", data["keys"][0])
        self.assertEqual(len(data["keys"][0]["key_hash"]), 64)  # sha256 hex

    def test_wrong_key_fails(self):
        self.store.create("acme", "starter")
        self.assertIsNone(self.store.verify("tg_live_" + "x" * 32))
        self.assertIsNone(self.store.verify(""))
        self.assertIsNone(self.store.verify("not-a-key"))

    def test_revoke_blocks(self):
        record, plaintext = self.store.create("acme", "starter")
        self.assertIsNotNone(self.store.verify(plaintext))
        self.store.revoke(record.id)
        self.assertIsNone(self.store.verify(plaintext))
        # Revoked keys still listed, marked revoked.
        self.assertTrue(self.store.find(record.id).revoked)

    def test_reload_picks_up_external_revoke(self):
        # Regression: a long-running server holds a stale in-memory copy.
        # A revoke issued by a separate CLI process must take effect after
        # load(), and a later record_use() must not silently un-revoke it.
        record, plaintext = self.store.create("acme", "starter")
        server_store = KeyStore(self.path)  # stale copy, as the server holds
        self.assertIsNotNone(server_store.verify(plaintext))
        self.store.revoke(record.id)  # the CLI process revokes
        self.assertIsNotNone(server_store.verify(plaintext))  # stale: still sees it
        server_store.load()  # the server reloads before authenticating
        self.assertIsNone(server_store.verify(plaintext))
        # A record_use on the reloaded store must keep the revoke on disk.
        key = server_store.find(record.id)
        RateLimiter().record_use(server_store, key)
        reloaded = KeyStore(self.path)
        self.assertTrue(reloaded.find(record.id).revoked)

    def test_find_by_prefix(self):
        record, _ = self.store.create("acme", "starter")
        self.assertEqual(self.store.find(record.prefix).id, record.id)
        self.assertIsNone(self.store.find("tg_live_nope"))

    def test_plan_defaults(self):
        rec, _ = self.store.create("d", "demo")
        self.assertEqual((rec.rpm, rec.monthly_quota), (10, 100))
        rec, _ = self.store.create("s", "starter")
        self.assertEqual((rec.rpm, rec.monthly_quota), (60, 10_000))
        rec, _ = self.store.create("t", "team")
        self.assertEqual((rec.rpm, rec.monthly_quota), (300, 100_000))

    def test_unknown_plan_rejected(self):
        with self.assertRaises(ValueError):
            self.store.create("x", "enterprise")

    def test_persistence_roundtrip(self):
        record, plaintext = self.store.create("acme", "starter")
        reloaded = KeyStore(self.path)
        self.assertIsNotNone(reloaded.verify(plaintext))
        self.assertEqual(reloaded.find(record.id).name, "acme")


class TestRateLimiter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = KeyStore(Path(self.tmp.name) / "api_keys.json")
        self.limiter = RateLimiter()

    def tearDown(self):
        self.tmp.cleanup()

    def test_bucket_allows_up_to_rpm_then_blocks(self):
        record, _ = self.store.create("d", "demo")  # 10/min
        allowed = sum(self.limiter.allow(record)[0] for _ in range(10))
        self.assertEqual(allowed, 10)
        ok, remaining, retry = self.limiter.allow(record)
        self.assertFalse(ok)
        self.assertEqual(remaining, 0)
        self.assertGreater(retry, 0)

    def test_quota_blocks_when_exhausted(self):
        record, _ = self.store.create("d", "demo", monthly_quota=2)
        self.assertTrue(self.limiter.check_quota(record))
        self.limiter.record_use(self.store, record)
        self.limiter.record_use(self.store, record)
        self.assertFalse(self.limiter.check_quota(record))

    def test_record_use_persists_counters(self):
        record, _ = self.store.create("d", "demo")
        self.limiter.record_use(self.store, record)
        reloaded = KeyStore(self.store.path)
        found = reloaded.find(record.id)
        self.assertEqual(found.requests_total, 1)
        self.assertEqual(found.used_this_month, 1)
        self.assertIsNotNone(found.last_seen_at)


if __name__ == "__main__":
    unittest.main()
