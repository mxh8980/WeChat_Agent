from __future__ import annotations

from typing import Any

from intel_agent.collectors.base import (
    build_http_client,
    canonicalize_url,
    clean_html,
    parse_iso_datetime,
)
from intel_agent.models import RawItem

HF_DAILY_PAPERS_URL = "https://huggingface.co/api/daily_papers"


def fetch_huggingface_papers(
    cfg: dict[str, Any],
    *,
    proxy: str = "",
    verify_ssl: bool = True,
) -> list[RawItem]:
    if not cfg.get("enabled", True):
        return []

    min_upvotes = int(cfg.get("min_upvotes", 8))
    max_items = int(cfg.get("max_items", 35))
    source_weight = float(cfg.get("source_weight", 1.30))

    with build_http_client(timeout=18.0, proxy=proxy, verify_ssl=verify_ssl) as client:
        resp = client.get(HF_DAILY_PAPERS_URL)
        resp.raise_for_status()
        rows = resp.json()

    items: list[RawItem] = []
    for row in rows[:max_items]:
        paper = row.get("paper") or {}
        paper_id = paper.get("id") or ""
        title = clean_html(row.get("title") or paper.get("title") or "", max_len=240)
        if not title or not paper_id:
            continue

        upvotes = int(paper.get("upvotes") or 0)
        if upvotes < min_upvotes:
            continue

        url = f"https://huggingface.co/papers/{paper_id}"
        summary_raw = paper.get("ai_summary") or paper.get("summary") or row.get("summary") or ""
        summary = clean_html(summary_raw, max_len=700)
        published_at = parse_iso_datetime(row.get("publishedAt") or paper.get("publishedAt"))
        github_repo = paper.get("githubRepo") or ""
        github_stars = int(paper.get("githubStars") or 0)

        items.append(
            RawItem(
                source_name="HuggingFace Daily Papers",
                source_type="huggingface",
                title=title,
                url=url,
                canonical_url=canonicalize_url(url),
                summary=summary,
                published_at=published_at,
                lang="en",
                domain_hint="auto",
                source_weight=source_weight,
                require_keyword_match=False,
                metrics={
                    "upvotes": upvotes,
                    "comments": int(row.get("numComments") or 0),
                    "github_repo": github_repo,
                    "stars": github_stars,
                },
                tags=[t for t in (paper.get("ai_keywords") or [])[:6] if isinstance(t, str)],
            )
        )
    return items
