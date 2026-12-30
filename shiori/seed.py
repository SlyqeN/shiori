"""Populate the demo library from AniList and local defaults."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from .anilist import fetch_by_ids
from .nosql import DocumentStore

LIBRARY_SEED: List[Dict] = [
    {"id": 154587, "title_ru": "Фрирен: В последний путь", "status": "watching", "progress": 22, "user_score": 9.8, "note": "Невероятная атмосфера и музыка Эвана Колла"},
    {"id": 9253,   "title_ru": "Врата Штейна", "status": "completed", "progress": 24, "user_score": 10.0, "note": "Эталонный sci-fi триллер про петли времени"},
    {"id": 120377, "title_ru": "Киберпанк: Бегущие по краю", "status": "completed", "progress": 10, "user_score": 9.5, "note": "Trigger + неоновый Найт-Сити"},
    {"id": 171018, "title_ru": "Дандадан", "status": "watching", "progress": 9, "user_score": 9.1, "note": "Безумная динамика и режиссура Science SARU"},
    {"id": 21507,  "title_ru": "Моб Психо 100", "status": "completed", "progress": 12, "user_score": 9.3, "note": "Топовая анимация Bones и крутой рост героя"},
    {"id": 101348, "title_ru": "Сага о Винланде", "status": "watching", "progress": 16, "user_score": 9.4, "note": "Сильная историческая драма"},
    {"id": 130003, "title_ru": "Одинокий рокер!", "status": "completed", "progress": 12, "user_score": 9.2, "note": "Лучшая комедия про интроверта с гитарой"},
    {"id": 1575,   "title_ru": "Код Гиас: Восстание Лелуша", "status": "completed", "progress": 25, "user_score": 9.6, "note": "Интеллектуальные шахматы и мощный финал"},
    {"id": 21827,  "title_ru": "Вайолет Эвергарден", "status": "completed", "progress": 13, "user_score": 9.4, "note": "Визуальный шедевр Kyoto Animation"},
    {"id": 127230, "title_ru": "Человек-бензопила", "status": "watching", "progress": 8, "user_score": 8.9, "note": "Кинематографичная постановка MAPPA"},
    {"id": 1,      "title_ru": "Ковбой Бибоп", "status": "planned", "progress": 0, "user_score": None, "note": "Классика нуар-сайфая в очереди"},
    {"id": 5114,   "title_ru": "Стальной алхимик: Братство", "status": "completed", "progress": 64, "user_score": 9.7, "note": "Идеально выстроенный сюжет"},
]

CATALOG_EXTRA_IDS: List[int] = [
    97986,   # Made in Abyss
    11061,   # Hunter x Hunter
    16498,   # Attack on Titan
    113415,  # Jujutsu Kaisen
    140960,  # Spy x Family
    21234,   # Erased
    1535,    # Death Note
]

EXTRA_RU = {
    97986: "Созданный в Бездне",
    11061: "Охотник x Охотник",
    16498: "Атака титанов",
    113415: "Магическая битва",
    140960: "Семья шпиона",
    21234: "Город, в котором меня нет",
    1535: "Тетрадь смерти",
}


def ensure_seeded(db: DocumentStore, posters_dir: Path) -> None:
    lib = db.collection("library", indexed_fields=("status", "genres", "anilist_id"))
    cat = db.collection("catalog", indexed_fields=("genres", "anilist_id", "format"))
    act = db.collection("activity", indexed_fields=("action",))

    if lib.count() > 0 and cat.count() > 0:
        return

    all_ids = [x["id"] for x in LIBRARY_SEED] + [i for i in CATALOG_EXTRA_IDS if i not in {x["id"] for x in LIBRARY_SEED}]
    fetched = {}
    try:
        for item in fetch_by_ids(all_ids, posters_dir=posters_dir):
            fetched[item["anilist_id"]] = item
    except Exception:
        fetched = {}

    for item in fetched.values():
        aid = item["anilist_id"]
        ru = next((s["title_ru"] for s in LIBRARY_SEED if s["id"] == aid), EXTRA_RU.get(aid, item["title"]))
        item["title_ru"] = ru
        cat.upsert_by_id(str(aid), item)

    for s in LIBRARY_SEED:
        aid = s["id"]
        meta = fetched.get(aid) or {
            "_id": str(aid),
            "anilist_id": aid,
            "title": s["title_ru"],
            "romaji": s["title_ru"],
            "title_ru": s["title_ru"],
            "episodes": max(12, s["progress"]),
            "year": 2023,
            "anilist_score": 8.9,
            "genres": ["Драма", "Фэнтези"],
            "studio": "Anime Studio",
            "format": "TV",
            "cover": "",
            "accent": "#38bdf8",
            "description": "",
        }
        doc = {
            **meta,
            "title_ru": s["title_ru"],
            "status": s["status"],
            "progress": s["progress"],
            "user_score": s["user_score"],
            "note": s["note"],
        }
        lib.upsert_by_id(str(aid), doc)

    if act.count() == 0:
        for entry in [
            {"action": "PROGRESS", "title": "Провожающая в последний путь Фрирен", "detail": "Серия 22 / 28 · POST /api/v1/library/154587/progress"},
            {"action": "SCORE", "title": "Врата Штейна", "detail": "Оценка 10.0 ★ · PATCH /api/v1/library/9253"},
            {"action": "SYNC", "title": "AniList GraphQL", "detail": f"Синхронизировано {cat.count()} документов в NoSQL"},
        ]:
            act.insert_one(entry)
