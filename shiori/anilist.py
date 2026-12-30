"""Live AniList GraphQL API client with local poster caching."""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

ANILIST_URL = "https://graphql.anilist.co"

GENRE_RU = {
    "Action": "Экшен",
    "Adventure": "Приключения",
    "Comedy": "Комедия",
    "Drama": "Драма",
    "Fantasy": "Фэнтези",
    "Mystery": "Детектив",
    "Psychological": "Психология",
    "Romance": "Романтика",
    "Sci-Fi": "Фантастика",
    "Slice of Life": "Повседневность",
    "Supernatural": "Мистика",
    "Thriller": "Триллер",
    "Music": "Музыка",
    "Mecha": "Меха",
    "Horror": "Хоррор",
    "Sports": "Спорт",
}

MEDIA_FIELDS = """
id
title { romaji english native }
episodes
seasonYear
averageScore
popularity
genres
format
status
coverImage { extraLarge large color }
bannerImage
studios(isMain: true) { nodes { name } }
description(asHtml: false)
"""


def _graphql(query: str, variables: Optional[Dict[str, Any]] = None, timeout: int = 10) -> Dict[str, Any]:
    body = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    req = urllib.request.Request(
        ANILIST_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "ShioriAnimeTracker/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _clean_desc(text: Optional[str]) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<[^>]+>", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:260] + ("..." if len(cleaned) > 260 else "")


def _normalize_media(m: Dict[str, Any], posters_dir: Optional[Path] = None) -> Dict[str, Any]:
    anilist_id = int(m["id"])
    title_obj = m.get("title") or {}
    title = title_obj.get("english") or title_obj.get("romaji") or f"Anime #{anilist_id}"
    romaji = title_obj.get("romaji") or title
    cover = (m.get("coverImage") or {}).get("extraLarge") or (m.get("coverImage") or {}).get("large") or ""
    accent = (m.get("coverImage") or {}).get("color") or "#38bdf8"
    studios = [s["name"] for s in ((m.get("studios") or {}).get("nodes") or []) if s.get("name")]
    genres_en = m.get("genres") or []
    genres_ru = [GENRE_RU.get(g, g) for g in genres_en]

    local_cover = cover
    if posters_dir and cover:
        posters_dir.mkdir(parents=True, exist_ok=True)
        fname = f"anime_{anilist_id}.jpg"
        fpath = posters_dir / fname
        if not fpath.exists():
            try:
                req = urllib.request.Request(cover, headers={"User-Agent": "ShioriAnimeTracker/1.0"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    fpath.write_bytes(r.read())
            except Exception:
                pass
        if fpath.exists() and fpath.stat().st_size > 1000:
            local_cover = f"/static/posters/{fname}"

    return {
        "_id": str(anilist_id),
        "anilist_id": anilist_id,
        "title": title,
        "romaji": romaji,
        "native": title_obj.get("native") or "",
        "episodes": m.get("episodes") or 12,
        "year": m.get("seasonYear") or 2024,
        "anilist_score": round((m.get("averageScore") or 80) / 10.0, 1),
        "popularity": m.get("popularity") or 0,
        "genres": genres_ru,
        "genres_en": genres_en,
        "studio": studios[0] if studios else "Studio",
        "format": m.get("format") or "TV",
        "cover": local_cover,
        "cover_remote": cover,
        "accent": accent,
        "description": _clean_desc(m.get("description")),
    }


def fetch_by_ids(ids: List[int], posters_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    query = f"""
    query ($ids: [Int]) {{
      Page(perPage: 50) {{
        media(id_in: $ids, type: ANIME) {{
          {MEDIA_FIELDS}
        }}
      }}
    }}
    """
    data = _graphql(query, {"ids": ids})
    items = (data.get("data") or {}).get("Page", {}).get("media") or []
    by_id = {int(m["id"]): _normalize_media(m, posters_dir) for m in items}
    return [by_id[i] for i in ids if i in by_id]


def search_anime(term: str, limit: int = 12, posters_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    query = f"""
    query ($search: String, $perPage: Int) {{
      Page(perPage: $perPage) {{
        media(search: $search, type: ANIME, sort: POPULARITY_DESC) {{
          {MEDIA_FIELDS}
        }}
      }}
    }}
    """
    data = _graphql(query, {"search": term, "perPage": limit})
    items = (data.get("data") or {}).get("Page", {}).get("media") or []
    return [_normalize_media(m, posters_dir) for m in items]


def fetch_trending(limit: int = 16, posters_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    query = f"""
    query ($perPage: Int) {{
      Page(perPage: $perPage) {{
        media(type: ANIME, sort: SCORE_DESC, status_not: NOT_YET_RELEASED) {{
          {MEDIA_FIELDS}
        }}
      }}
    }}
    """
    data = _graphql(query, {"perPage": limit})
    items = (data.get("data") or {}).get("Page", {}).get("media") or []
    return [_normalize_media(m, posters_dir) for m in items]
