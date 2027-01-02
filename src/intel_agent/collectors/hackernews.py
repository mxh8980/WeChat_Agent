from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from intel_agent.collectors.base import build_http_client, canonicalize_url, clean_html
from intel_agent.models import RawItem

HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search"


def fetch_hackernews(
    cfg: dict[str, Any],
    *,
    proxy: str = "",
    verify_ssl: bool = True,
) -> list[RawItem]:
    if not cfg.get("enabled", True):
        return []

    lookback_hours = int(cfg.get("lookback_hours", 96))
    min_points = int(cfg.get("min_points", 20))
    source_weight = float(cfg.get("source_weight", 1.35))
    since_ts = int(time.time()) - lookback_hours * 3600

    items: list[RawItem] = []
    seen_ids: set[str] = set()

    with build_http_client(timeout=15.0, proxy=proxy, verify_ssl=verify_ssl) as client:
        for q_cfg in cfg.get("queries", []):
            params = {
                "query": q_cfg["query"],
                "tags": "story",
                "numericFilters": f"created_at_i>{since_ts},points>={min_points}",
                "hitsPerPage": int(q_cfg.get("hits_per_page", 20)),
            }
            resp = client.get(HN_SEARCH_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()

            for hit in payload.get("hits", []):
                oid = str(hit.get("objectID", ""))
                if not oid or oid in seen_ids:
                    continue
                seen_ids.add(oid)

                title = clean_html(hit.get("title") or "", max_len=240)
                url = (hit.get("url") or f"https://news.ycombinator.com/item?id={oid}").strip()
                if not title:
                    continue

                created_i = hit.get("created_at_i")
                published_at = (
                    datetime.fromtimestamp(int(created_i), tz=timezone.utc) if created_i else None
                )
                points = int(hit.get("points") or 0)
                comments = int(hit.get("num_comments") or 0)
                story_text = clean_html(hit.get("story_text") or "", max_len=500)
                summary = story_text or f"Hacker News 讨论：{points} points，{comments} 条评论。"

                items.append(
                    RawItem(
                        source_name="Hacker News",
                        source_type="hackernews",
                        title=title,
                        url=url,
                        canonical_url=canonicalize_url(url),
                        summary=summary,
                        published_at=published_at,
                        lang="en",
                        domain_hint=q_cfg.get("domain_hint", "auto"),
                        source_weight=source_weight,
                        require_keyword_match=True,
                        metrics={
                            "points": points,
                            "comments": comments,
                            "hn_url": f"https://news.ycombinator.com/item?id={oid}",
                        },
                    )
                )
    return items
