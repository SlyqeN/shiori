"""Unit & Integration tests for SHIORI NoSQL Engine and REST API."""

import json
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from shiori.api import ShioriService, create_server
from shiori.nosql import DocumentStore, KVCache


class TestNoSQLEngine(unittest.TestCase):
    def test_document_store_crud_and_secondary_indexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = DocumentStore(Path(tmp))
            col = db.collection("library", indexed_fields=("status", "genres"))
            doc = col.insert_one({"_id": "100", "title": "Steins;Gate", "status": "watching", "genres": ["Sci-Fi", "Thriller"]})
            self.assertEqual(doc["_id"], "100")
            self.assertEqual(len(col.find({"status": "watching"})), 1)
            self.assertEqual(len(col.find({"genres": "Sci-Fi"})), 1)

            col.update_one("100", {"status": "completed"})
            self.assertEqual(len(col.find({"status": "watching"})), 0)
            self.assertEqual(len(col.find({"status": "completed"})), 1)

            # Persistence check
            db2 = DocumentStore(Path(tmp))
            col2 = db2.collection("library", indexed_fields=("status", "genres"))
            self.assertEqual(col2.find_one({"_id": "100"})["status"], "completed")

            self.assertTrue(col.delete_one("100"))
            self.assertIsNone(col.find_one({"_id": "100"}))

    def test_kv_cache_ttl_and_lru_eviction(self):
        cache = KVCache(max_keys=2, default_ttl=10)
        cache.set("k1", {"a": 1}, ttl=1)
        cache.set("k2", {"b": 2}, ttl=10)
        self.assertEqual(cache.get("k1"), {"a": 1})
        cache.set("k3", {"c": 3}, ttl=10)  # Evicts k2 (LRU)
        self.assertIsNone(cache.get("k2"))
        time.sleep(1.1)
        self.assertIsNone(cache.get("k1"))  # Expired by TTL
        self.assertGreaterEqual(cache.evictions, 2)


class TestRestAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(__file__).resolve().parent.parent
        cls.service = ShioriService(data_dir=Path(cls.tmp.name), static_dir=root / "static", seed=False)
        cls.server = create_server("127.0.0.1", 0, cls.service)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def _req(self, method: str, path: str, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), json.loads(resp.read().decode("utf-8"))

    def test_rest_lifecycle_and_cache_invalidation(self):
        code, _, health = self._req("GET", "/api/v1/health")
        self.assertEqual(code, 200)
        self.assertEqual(health["status"], "ok")

        # Exercise the local fallback without contacting AniList.
        with patch("shiori.api.fetch_by_ids", side_effect=OSError("offline")):
            code, _, created = self._req("POST", "/api/v1/library", {
                "anilist_id": 999999,
                "title": "Test Anime",
                "episodes": 12,
                "status": "watching",
                "progress": 5,
                "user_score": 9.0,
                "genres": ["Фантастика", "Драма"],
            })
        self.assertEqual(code, 201)
        self.assertEqual(created["progress"], 5)

        # Analytics MISS then HIT
        _, hdr1, a1 = self._req("GET", "/api/v1/analytics")
        self.assertEqual(hdr1.get("X-Cache"), "MISS")
        self.assertEqual(a1["total_episodes"], 5)

        _, hdr2, _ = self._req("GET", "/api/v1/analytics")
        self.assertEqual(hdr2.get("X-Cache"), "HIT")

        # Increment progress invalidates cache
        code, _, updated = self._req("POST", "/api/v1/library/999999/progress", {"delta": 1})
        self.assertEqual(code, 200)
        self.assertEqual(updated["progress"], 6)

        _, hdr3, a3 = self._req("GET", "/api/v1/analytics")
        self.assertEqual(hdr3.get("X-Cache"), "MISS")
        self.assertEqual(a3["total_episodes"], 6)

        # Delete
        code, _, deleted = self._req("DELETE", "/api/v1/library/999999")
        self.assertEqual(code, 200)
        self.assertTrue(deleted["deleted"])


if __name__ == "__main__":
    unittest.main()
