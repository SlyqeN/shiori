"""Indexed JSON collections and a process-local TTL/LRU cache."""

from __future__ import annotations

import copy
import json
import os
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional


class DocumentCollection:
    """Thread-safe schemaless JSON document collection with secondary indexes."""

    def __init__(self, name: str, storage_path: Path, indexed_fields: Iterable[str] = ()):
        self.name = name
        self.storage_path = storage_path
        self._lock = threading.RLock()
        self._docs: Dict[str, Dict[str, Any]] = {}
        self._indexed_fields = set(indexed_fields)
        self._indexes: Dict[str, Dict[Any, set]] = {f: {} for f in self._indexed_fields}
        self._load()

    def _load(self) -> None:
        if not self.storage_path.exists():
            return
        try:
            raw = json.loads(self.storage_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for doc in raw:
                    if isinstance(doc, dict) and "_id" in doc:
                        self._docs[str(doc["_id"])] = doc
            self._rebuild_indexes()
        except Exception:
            self._docs = {}
            self._rebuild_indexes()

    def _persist(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.storage_path.with_suffix(".tmp")
        payload = json.dumps(list(self._docs.values()), ensure_ascii=False, indent=2)
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, self.storage_path)

    def _rebuild_indexes(self) -> None:
        self._indexes = {f: {} for f in self._indexed_fields}
        for doc_id, doc in self._docs.items():
            self._index_doc(doc_id, doc)

    def _index_doc(self, doc_id: str, doc: Dict[str, Any]) -> None:
        for field in self._indexed_fields:
            val = doc.get(field)
            if isinstance(val, list):
                for item in val:
                    self._indexes[field].setdefault(item, set()).add(doc_id)
            elif val is not None:
                self._indexes[field].setdefault(val, set()).add(doc_id)

    def _unindex_doc(self, doc_id: str, doc: Dict[str, Any]) -> None:
        for field in self._indexed_fields:
            val = doc.get(field)
            if isinstance(val, list):
                for item in val:
                    bucket = self._indexes[field].get(item)
                    if bucket:
                        bucket.discard(doc_id)
            elif val is not None:
                bucket = self._indexes[field].get(val)
                if bucket:
                    bucket.discard(doc_id)

    @staticmethod
    def _matches(doc: Dict[str, Any], query: Dict[str, Any]) -> bool:
        for key, cond in query.items():
            val = doc.get(key)
            if isinstance(cond, dict):
                for op, target in cond.items():
                    if op == "$eq" and val != target:
                        return False
                    elif op == "$ne" and val == target:
                        return False
                    elif op == "$gte" and (val is None or val < target):
                        return False
                    elif op == "$lte" and (val is None or val > target):
                        return False
                    elif op == "$in":
                        if isinstance(val, list):
                            if not any(v in target for v in val):
                                return False
                        elif val not in target:
                            return False
                    elif op == "$contains":
                        if isinstance(val, list):
                            if target not in val:
                                return False
                        elif not isinstance(val, str) or str(target).lower() not in val.lower():
                            return False
            else:
                if isinstance(val, list):
                    if cond not in val:
                        return False
                elif val != cond:
                    return False
        return True

    def insert_one(self, doc: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            stored = copy.deepcopy(doc)
            doc_id = str(stored.get("_id") or uuid.uuid4().hex[:12])
            stored["_id"] = doc_id
            now = int(time.time())
            stored.setdefault("created_at", now)
            stored["updated_at"] = now
            self._docs[doc_id] = stored
            self._index_doc(doc_id, stored)
            self._persist()
            return copy.deepcopy(stored)

    def upsert_by_id(self, doc_id: str, doc: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            existing = self._docs.get(doc_id)
            if existing:
                self._unindex_doc(doc_id, existing)
            stored = copy.deepcopy(doc)
            stored["_id"] = str(doc_id)
            now = int(time.time())
            stored.setdefault("created_at", existing["created_at"] if existing else now)
            stored["updated_at"] = now
            self._docs[str(doc_id)] = stored
            self._index_doc(str(doc_id), stored)
            self._persist()
            return copy.deepcopy(stored)

    def find_one(self, query: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            if "_id" in query and len(query) == 1:
                doc = self._docs.get(str(query["_id"]))
                return copy.deepcopy(doc) if doc else None
            results = self.find(query, limit=1)
            return results[0] if results else None

    def find(
        self,
        query: Optional[Dict[str, Any]] = None,
        sort_by: Optional[str] = None,
        descending: bool = True,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        query = query or {}
        with self._lock:
            candidate_ids: Optional[set] = None
            for field, cond in query.items():
                if field in self._indexed_fields and not isinstance(cond, dict):
                    matched = self._indexes[field].get(cond, set())
                    candidate_ids = set(matched) if candidate_ids is None else (candidate_ids & matched)

            if candidate_ids is not None:
                docs = [self._docs[i] for i in candidate_ids if i in self._docs]
            else:
                docs = list(self._docs.values())

            filtered = [copy.deepcopy(d) for d in docs if self._matches(d, query)]
            if sort_by:
                filtered.sort(key=lambda d: (d.get(sort_by) is None, d.get(sort_by, 0)), reverse=descending)
            if limit is not None:
                filtered = filtered[:limit]
            return filtered

    def update_one(self, doc_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            doc = self._docs.get(str(doc_id))
            if not doc:
                return None
            self._unindex_doc(str(doc_id), doc)
            for k, v in patch.items():
                if k != "_id":
                    doc[k] = copy.deepcopy(v)
            doc["updated_at"] = int(time.time())
            self._index_doc(str(doc_id), doc)
            self._persist()
            return copy.deepcopy(doc)

    def delete_one(self, doc_id: str) -> bool:
        with self._lock:
            doc = self._docs.pop(str(doc_id), None)
            if not doc:
                return False
            self._unindex_doc(str(doc_id), doc)
            self._persist()
            return True

    def count(self, query: Optional[Dict[str, Any]] = None) -> int:
        if not query:
            with self._lock:
                return len(self._docs)
        return len(self.find(query))

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            size_bytes = self.storage_path.stat().st_size if self.storage_path.exists() else 0
            return {
                "collection": self.name,
                "documents": len(self._docs),
                "indexes": sorted(self._indexed_fields),
                "size_kb": round(size_bytes / 1024, 2),
            }


class DocumentStore:
    """Keep each collection in a separate JSON file."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.collections: Dict[str, DocumentCollection] = {}
        self.engine_name = "ShioriDocDB (JSON Document NoSQL)"

    def collection(self, name: str, indexed_fields: Iterable[str] = ()) -> DocumentCollection:
        if name not in self.collections:
            self.collections[name] = DocumentCollection(
                name=name,
                storage_path=self.data_dir / f"{name}.json",
                indexed_fields=indexed_fields,
            )
        return self.collections[name]

    def stats(self) -> Dict[str, Any]:
        cols = [c.stats() for c in self.collections.values()]
        return {
            "engine": self.engine_name,
            "total_documents": sum(c["documents"] for c in cols),
            "collections": cols,
        }


class KVCache:
    """Thread-safe in-memory cache with per-key TTL and LRU eviction."""

    def __init__(self, max_keys: int = 256, default_ttl: int = 600):
        self.max_keys = max_keys
        self.default_ttl = default_ttl
        self._lock = threading.RLock()
        self._store: OrderedDict[str, tuple[Any, float]] = OrderedDict()
        self.hits = 0
        self.misses = 0
        self.evictions = 0
        self.writes = 0

    def _purge_expired(self) -> None:
        now = time.time()
        expired = [k for k, (_, exp) in self._store.items() if exp <= now]
        for k in expired:
            self._store.pop(k, None)
            self.evictions += 1

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            item = self._store.get(key)
            if item is None:
                self.misses += 1
                return None
            val, exp = item
            if exp <= time.time():
                self._store.pop(key, None)
                self.evictions += 1
                self.misses += 1
                return None
            self._store.move_to_end(key)
            self.hits += 1
            return copy.deepcopy(val)

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        ttl_sec = self.default_ttl if ttl is None else max(1, int(ttl))
        with self._lock:
            self._purge_expired()
            if key in self._store:
                self._store.move_to_end(key)
            elif len(self._store) >= self.max_keys:
                self._store.popitem(last=False)
                self.evictions += 1
            self._store[key] = (copy.deepcopy(value), time.time() + ttl_sec)
            self.writes += 1

    def get_or_compute(self, key: str, compute_fn: Callable[[], Any], ttl: Optional[int] = None) -> tuple[Any, bool]:
        cached = self.get(key)
        if cached is not None:
            return cached, True
        val = compute_fn()
        self.set(key, val, ttl=ttl)
        return val, False

    def invalidate_prefix(self, prefix: str) -> int:
        with self._lock:
            keys = [k for k in self._store if k.startswith(prefix)]
            for k in keys:
                self._store.pop(k, None)
            return len(keys)

    def flush(self) -> int:
        with self._lock:
            n = len(self._store)
            self._store.clear()
            return n

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            self._purge_expired()
            now = time.time()
            total = self.hits + self.misses
            hit_rate = round((self.hits / total) * 100, 1) if total > 0 else 100.0
            active_keys = [
                {"key": k, "ttl_left_sec": max(0, int(exp - now))}
                for k, (_, exp) in list(self._store.items())[-12:]
            ]
            return {
                "engine": "Shiori KVCache (in memory)",
                "active_keys": len(self._store),
                "max_keys": self.max_keys,
                "hits": self.hits,
                "misses": self.misses,
                "writes": self.writes,
                "evictions": self.evictions,
                "hit_rate_pct": hit_rate,
                "keys": active_keys,
            }
