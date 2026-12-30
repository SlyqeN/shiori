"""Genre/Studio Affinity Recommendation Engine & Analytics aggregator."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List


def compute_analytics(library_docs: List[Dict[str, Any]]) -> Dict[str, Any]:
    status_counts = Counter(d.get("status", "planned") for d in library_docs)
    total_episodes = sum(int(d.get("progress") or 0) for d in library_docs)
    scored = [float(d["user_score"]) for d in library_docs if d.get("user_score")]
    avg_score = round(sum(scored) / len(scored), 2) if scored else 0.0

    genre_weights: Dict[str, float] = defaultdict(float)
    genre_counts: Counter = Counter()
    score_hist: Counter = Counter()

    for d in library_docs:
        score = float(d.get("user_score") or 7.5)
        if d.get("user_score"):
            score_hist[int(round(score))] += 1
        for g in d.get("genres") or []:
            genre_counts[g] += 1
            genre_weights[g] += score

    max_w = max(genre_weights.values()) if genre_weights else 1.0
    top_genres = [
        {
            "genre": g,
            "count": genre_counts[g],
            "affinity": round((w / max_w) * 100),
        }
        for g, w in sorted(genre_weights.items(), key=lambda x: x[1], reverse=True)[:7]
    ]

    return {
        "total_titles": len(library_docs),
        "watching": status_counts.get("watching", 0),
        "completed": status_counts.get("completed", 0),
        "planned": status_counts.get("planned", 0),
        "dropped": status_counts.get("dropped", 0),
        "total_episodes": total_episodes,
        "hours_watched": round((total_episodes * 24) / 60.0, 1),
        "avg_score": avg_score,
        "top_genres": top_genres,
        "score_distribution": {str(k): score_hist.get(k, 0) for k in range(6, 11)},
    }


def compute_recommendations(
    library_docs: List[Dict[str, Any]],
    catalog_docs: List[Dict[str, Any]],
    limit: int = 6,
) -> List[Dict[str, Any]]:
    owned_ids = {str(d.get("anilist_id") or d.get("_id")) for d in library_docs}

    genre_affinity: Dict[str, float] = defaultdict(float)
    studio_affinity: Dict[str, float] = defaultdict(float)
    for d in library_docs:
        weight = max(1.0, float(d.get("user_score") or 7.5) - 4.0)
        for g in d.get("genres") or []:
            genre_affinity[g] += weight
        if d.get("studio"):
            studio_affinity[d["studio"]] += weight * 0.6

    max_g = max(genre_affinity.values()) if genre_affinity else 1.0
    scored_candidates: List[Dict[str, Any]] = []

    for item in catalog_docs:
        cid = str(item.get("anilist_id") or item.get("_id"))
        if cid in owned_ids:
            continue
        genres = item.get("genres") or []
        g_score = sum(genre_affinity.get(g, 0.0) for g in genres) / (max_g * max(1, len(genres)))
        s_bonus = 0.12 if studio_affinity.get(item.get("studio", ""), 0) > 0 else 0.0
        rating_norm = float(item.get("anilist_score") or 8.0) / 10.0
        match_pct = min(99, max(62, int(round((g_score * 0.55 + rating_norm * 0.35 + s_bonus) * 100))))

        matched_genres = [g for g in genres if genre_affinity.get(g, 0) > 0][:3]
        scored_candidates.append(
            {
                **item,
                "match_pct": match_pct,
                "reason": (
                    f"Совпадение по жанрам: {', '.join(matched_genres)}"
                    if matched_genres
                    else f"Высокий рейтинг сообщества ({item.get('anilist_score', 8.5)}/10)"
                ),
            }
        )

    scored_candidates.sort(key=lambda x: (x["match_pct"], x.get("anilist_score", 0)), reverse=True)
    return scored_candidates[:limit]
