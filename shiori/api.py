"""REST API v1 Router & HTTP Server for SHIORI."""

from __future__ import annotations

import json
import mimetypes
import re
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from .anilist import fetch_by_ids, search_anime
from .nosql import DocumentStore, KVCache
from .recommender import compute_analytics, compute_recommendations
from .seed import ensure_seeded

VALID_STATUSES = {"watching", "completed", "planned", "dropped"}


class ShioriService:
    """Core backend service wiring NoSQL DocumentStore, KV Cache, and AniList API."""

    def __init__(self, data_dir: Path, static_dir: Path, seed: bool = True):
        self.data_dir = Path(data_dir)
        self.static_dir = Path(static_dir)
        self.posters_dir = self.static_dir / "posters"
        self.db = DocumentStore(self.data_dir)
        self.cache = KVCache(max_keys=256, default_ttl=600)
        self.library = self.db.collection("library", indexed_fields=("status", "genres", "anilist_id"))
        self.catalog = self.db.collection("catalog", indexed_fields=("genres", "anilist_id", "format"))
        self.activity = self.db.collection("activity", indexed_fields=("action",))
        self.started_at = time.time()
        self.total_requests = 0

        if seed:
            ensure_seeded(self.db, self.posters_dir)

    def _invalidate_derived_cache(self) -> None:
        self.cache.invalidate_prefix("analytics:")
        self.cache.invalidate_prefix("recs:")

    def list_library(self, status: Optional[str] = None, genre: Optional[str] = None, q: Optional[str] = None) -> Dict[str, Any]:
        query: Dict[str, Any] = {}
        if status and status in VALID_STATUSES:
            query["status"] = status
        if genre:
            query["genres"] = genre
        docs = self.library.find(query, sort_by="updated_at", descending=True)
        if q:
            ql = q.strip().lower()
            docs = [
                d for d in docs
                if ql in (d.get("title_ru") or "").lower()
                or ql in (d.get("title") or "").lower()
                or ql in (d.get("romaji") or "").lower()
            ]
        return {"items": docs, "total": len(docs)}

    def add_to_library(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        anilist_id = payload.get("anilist_id")
        if not anilist_id:
            return 400, {"error": "Field 'anilist_id' is required"}
        doc_id = str(anilist_id)
        status = payload.get("status", "planned")
        if status not in VALID_STATUSES:
            return 400, {"error": f"Invalid status '{status}'. Allowed: {sorted(VALID_STATUSES)}"}

        meta = self.catalog.find_one({"_id": doc_id})
        if not meta:
            try:
                fetched = fetch_by_ids([int(anilist_id)], posters_dir=self.posters_dir)
                if fetched:
                    meta = fetched[0]
                    meta.setdefault("title_ru", payload.get("title_ru") or meta["title"])
                    self.catalog.upsert_by_id(doc_id, meta)
            except Exception:
                meta = None
        if not meta:
            meta = {
                "_id": doc_id,
                "anilist_id": int(anilist_id),
                "title": payload.get("title") or f"Anime #{doc_id}",
                "title_ru": payload.get("title_ru") or payload.get("title") or f"Anime #{doc_id}",
                "romaji": payload.get("romaji") or payload.get("title") or "",
                "episodes": int(payload.get("episodes") or 12),
                "year": int(payload.get("year") or 2024),
                "anilist_score": float(payload.get("anilist_score") or 8.0),
                "genres": payload.get("genres") or ["Аниме"],
                "studio": payload.get("studio") or "Studio",
                "format": payload.get("format") or "TV",
                "cover": payload.get("cover") or "",
                "accent": payload.get("accent") or "#38bdf8",
                "description": payload.get("description") or "",
            }

        progress = max(0, int(payload.get("progress") or 0))
        episodes = int(meta.get("episodes") or 12)
        if progress > episodes:
            progress = episodes
        user_score = payload.get("user_score")
        if user_score is not None:
            user_score = round(min(10.0, max(1.0, float(user_score))), 1)

        doc = {
            **meta,
            "status": status,
            "progress": progress,
            "user_score": user_score,
            "note": str(payload.get("note") or "")[:240],
        }
        saved = self.library.upsert_by_id(doc_id, doc)
        self.activity.insert_one({
            "action": "ADD",
            "title": saved.get("title_ru") or saved.get("title"),
            "detail": f"Добавлено ({status}) · POST /api/v1/library",
        })
        self._invalidate_derived_cache()
        return 201, saved

    def update_library_item(self, doc_id: str, patch: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        existing = self.library.find_one({"_id": doc_id})
        if not existing:
            return 404, {"error": f"Library document '{doc_id}' not found"}

        clean: Dict[str, Any] = {}
        if "status" in patch:
            if patch["status"] not in VALID_STATUSES:
                return 400, {"error": f"Invalid status '{patch['status']}'"}
            clean["status"] = patch["status"]
        if "progress" in patch:
            ep_max = int(existing.get("episodes") or 999)
            prog = max(0, min(ep_max, int(patch["progress"])))
            clean["progress"] = prog
            if prog == ep_max and ep_max > 0:
                clean["status"] = "completed"
        if "user_score" in patch:
            val = patch["user_score"]
            clean["user_score"] = None if val is None else round(min(10.0, max(1.0, float(val))), 1)
        if "note" in patch:
            clean["note"] = str(patch["note"])[:240]

        updated = self.library.update_one(doc_id, clean)
        self.activity.insert_one({
            "action": "UPDATE",
            "title": existing.get("title_ru") or existing.get("title"),
            "detail": f"Обновлено · PATCH /api/v1/library/{doc_id}",
        })
        self._invalidate_derived_cache()
        return 200, updated  # type: ignore[return-value]

    def increment_progress(self, doc_id: str, delta: int = 1) -> Tuple[int, Dict[str, Any]]:
        existing = self.library.find_one({"_id": doc_id})
        if not existing:
            return 404, {"error": f"Library document '{doc_id}' not found"}
        ep_max = int(existing.get("episodes") or 999)
        new_prog = max(0, min(ep_max, int(existing.get("progress") or 0) + int(delta)))
        patch: Dict[str, Any] = {"progress": new_prog}
        if new_prog >= ep_max and ep_max > 0:
            patch["status"] = "completed"
        elif existing.get("status") == "planned" and new_prog > 0:
            patch["status"] = "watching"
        updated = self.library.update_one(doc_id, patch)
        self.activity.insert_one({
            "action": "PROGRESS",
            "title": existing.get("title_ru") or existing.get("title"),
            "detail": f"Серия {new_prog} / {ep_max} · POST /api/v1/library/{doc_id}/progress",
        })
        self._invalidate_derived_cache()
        return 200, updated  # type: ignore[return-value]

    def delete_library_item(self, doc_id: str) -> Tuple[int, Dict[str, Any]]:
        ok = self.library.delete_one(doc_id)
        if not ok:
            return 404, {"error": f"Library document '{doc_id}' not found"}
        self._invalidate_derived_cache()
        return 200, {"deleted": True, "_id": doc_id}

    def get_analytics(self) -> Dict[str, Any]:
        data, cache_hit = self.cache.get_or_compute(
            "analytics:summary",
            lambda: compute_analytics(self.library.find()),
            ttl=600,
        )
        return {**data, "cache_hit": cache_hit}

    def get_recommendations(self, limit: int = 6) -> Dict[str, Any]:
        key = f"recs:top:{limit}"
        items, cache_hit = self.cache.get_or_compute(
            key,
            lambda: compute_recommendations(self.library.find(), self.catalog.find(), limit=limit),
            ttl=600,
        )
        return {"items": items, "total": len(items), "cache_hit": cache_hit}

    def search_catalog(self, q: str) -> Dict[str, Any]:
        q_clean = q.strip()
        if not q_clean:
            docs = self.catalog.find(sort_by="anilist_score", descending=True)
            return {"items": docs, "source": "nosql:catalog", "cache_hit": False}

        cache_key = f"search:{q_clean.lower()}"
        def _do_search() -> List[Dict[str, Any]]:
            try:
                res = search_anime(q_clean, limit=10, posters_dir=self.posters_dir)
                for item in res:
                    item.setdefault("title_ru", item["title"])
                    self.catalog.upsert_by_id(item["_id"], item)
                return res
            except Exception:
                ql = q_clean.lower()
                return [
                    d for d in self.catalog.find()
                    if ql in (d.get("title") or "").lower() or ql in (d.get("title_ru") or "").lower()
                ]

        items, cache_hit = self.cache.get_or_compute(cache_key, _do_search, ttl=300)
        return {"items": items, "source": "anilist+nosql", "cache_hit": cache_hit}

    def nosql_stats(self) -> Dict[str, Any]:
        return {
            "uptime_sec": round(time.time() - self.started_at, 1),
            "total_requests": self.total_requests,
            "document_store": self.db.stats(),
            "kv_cache": self.cache.stats(),
            "recent_activity": self.activity.find(sort_by="created_at", descending=True, limit=8),
        }

    def openapi_spec(self) -> Dict[str, Any]:
        return {
            "openapi": "3.0.3",
            "info": {
                "title": "SHIORI — Anime Library NoSQL REST API",
                "version": "1.0.0",
                "description": "Local anime library, progress tracking and recommendations.",
            },
            "paths": {
                "/api/v1/health": {"get": {"summary": "Service health & NoSQL engine status"}},
                "/api/v1/library": {
                    "get": {"summary": "List watchlist documents with status/genre/query filtering"},
                    "post": {"summary": "Insert or upsert anime document into library collection"},
                },
                "/api/v1/library/{id}": {
                    "patch": {"summary": "Update status, progress, score, or note"},
                    "delete": {"summary": "Delete document from library collection"},
                },
                "/api/v1/library/{id}/progress": {"post": {"summary": "Increment episode progress and invalidate KV cache"}},
                "/api/v1/catalog": {"get": {"summary": "Search AniList GraphQL or query local NoSQL catalog"}},
                "/api/v1/recommendations": {"get": {"summary": "Weighted genre/studio affinity recommendations (KV cached)"}},
                "/api/v1/analytics": {"get": {"summary": "Aggregated library statistics & genre affinity (KV cached)"}},
                "/api/v1/nosql/stats": {"get": {"summary": "Live DocumentStore collections & KV Cache HIT/MISS telemetry"}},
                "/api/v1/nosql/cache/flush": {"post": {"summary": "Flush all TTL cache keys"}},
            },
        }


def make_handler(service: ShioriService):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def _send_json(self, status: int, data: Any, extra_headers: Optional[Dict[str, str]] = None) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Powered-By", "Shiori-NoSQL-API/1.0")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:
                return {}

        def _serve_static(self, rel_path: str) -> None:
            rel = rel_path.lstrip("/")
            if rel == "" or rel == "index.html":
                target = service.static_dir / "index.html"
            elif rel.startswith("static/"):
                target = service.static_dir / rel[len("static/"):]
            else:
                target = service.static_dir / rel

            try:
                target = target.resolve()
                if not str(target).startswith(str(service.static_dir.resolve())) or not target.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
                    return
            except Exception:
                self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
                return

            ctype, _ = mimetypes.guess_type(str(target))
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            service.total_requests += 1
            t0 = time.perf_counter()
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/api/v1/health":
                self._send_json(200, {"status": "ok", "engine": "ShioriDocDB + KVCache", "version": "1.0.0"})
            elif path == "/api/v1/openapi.json":
                self._send_json(200, service.openapi_spec())
            elif path == "/api/v1/library":
                res = service.list_library(
                    status=(qs.get("status") or [None])[0],
                    genre=(qs.get("genre") or [None])[0],
                    q=(qs.get("q") or [None])[0],
                )
                ms = round((time.perf_counter() - t0) * 1000, 2)
                self._send_json(200, res, {"X-Response-Time-Ms": str(ms)})
            elif path == "/api/v1/catalog":
                q = (qs.get("q") or [""])[0]
                res = service.search_catalog(q)
                ms = round((time.perf_counter() - t0) * 1000, 2)
                self._send_json(200, res, {"X-Cache": "HIT" if res.get("cache_hit") else "MISS", "X-Response-Time-Ms": str(ms)})
            elif path == "/api/v1/analytics":
                res = service.get_analytics()
                ms = round((time.perf_counter() - t0) * 1000, 2)
                self._send_json(200, res, {"X-Cache": "HIT" if res.get("cache_hit") else "MISS", "X-Response-Time-Ms": str(ms)})
            elif path == "/api/v1/recommendations":
                limit = int((qs.get("limit") or ["6"])[0])
                res = service.get_recommendations(limit=limit)
                ms = round((time.perf_counter() - t0) * 1000, 2)
                self._send_json(200, res, {"X-Cache": "HIT" if res.get("cache_hit") else "MISS", "X-Response-Time-Ms": str(ms)})
            elif path == "/api/v1/nosql/stats":
                self._send_json(200, service.nosql_stats())
            elif path.startswith("/api/"):
                self._send_json(404, {"error": f"Unknown API endpoint: {path}"})
            else:
                self._serve_static(path)

        def do_POST(self) -> None:
            service.total_requests += 1
            path = urlparse(self.path).path
            body = self._read_json()

            if path == "/api/v1/library":
                code, res = service.add_to_library(body)
                self._send_json(code, res)
            elif re.fullmatch(r"/api/v1/library/[^/]+/progress", path):
                doc_id = path.split("/")[4]
                code, res = service.increment_progress(doc_id, delta=int(body.get("delta", 1)))
                self._send_json(code, res)
            elif path == "/api/v1/nosql/cache/flush":
                flushed = service.cache.flush()
                self._send_json(200, {"flushed_keys": flushed})
            else:
                self._send_json(404, {"error": f"Unknown POST endpoint: {path}"})

        def do_PATCH(self) -> None:
            service.total_requests += 1
            path = urlparse(self.path).path
            body = self._read_json()
            if re.fullmatch(r"/api/v1/library/[^/]+", path):
                doc_id = path.split("/")[4]
                code, res = service.update_library_item(doc_id, body)
                self._send_json(code, res)
            else:
                self._send_json(404, {"error": f"Unknown PATCH endpoint: {path}"})

        def do_DELETE(self) -> None:
            service.total_requests += 1
            path = urlparse(self.path).path
            if re.fullmatch(r"/api/v1/library/[^/]+", path):
                doc_id = path.split("/")[4]
                code, res = service.delete_library_item(doc_id)
                self._send_json(code, res)
            else:
                self._send_json(404, {"error": f"Unknown DELETE endpoint: {path}"})

    return Handler


def create_server(host: str, port: int, service: ShioriService) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(service))
