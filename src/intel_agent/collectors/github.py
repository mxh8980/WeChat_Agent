from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from intel_agent.collectors.base import (
    build_http_client,
    canonicalize_url,
    clean_html,
    parse_iso_datetime,
)
from intel_agent.models import RawItem

GITHUB_SEARCH_URL = "https://api.github.com/search/repositories"


def fetch_github_search(
    cfg: dict[str, Any],
    *,
    github_token: str = "",
    proxy: str = "",
    verify_ssl: bool = True,
) -> list[RawItem]:
    if not cfg.get("enabled", True):
        return []

    lookback_days = int(cfg.get("lookback_days", 14))
    created_lookback_days = int(cfg.get("created_lookback_days", 60))
    min_stars = int(cfg.get("min_stars", 50))
    source_weight = float(cfg.get("source_weight", 1.30))
    pushed_after = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    created_after = (
        datetime.now(timezone.utc) - timedelta(days=created_lookback_days)
    ).strftime("%Y-%m-%d")

    headers = {"Accept": "application/vnd.github+json"}
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"

    items: list[RawItem] = []
    seen_urls: set[str] = set()

    with build_http_client(
        timeout=15.0, proxy=proxy, verify_ssl=verify_ssl, headers=headers
    ) as client:
        for q_cfg in cfg.get("queries", []):
            query = f"{q_cfg['q']} created:>={created_after} pushed:>={pushed_after}"
            params = {
                "q": query,
                "sort": "stars",
                "order": "desc",
                "per_page": int(q_cfg.get("per_page", 12)),
            }
            resp = client.get(GITHUB_SEARCH_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()

            for repo in payload.get("items", []):
                stars = int(repo.get("stargazers_count") or 0)
                forks = int(repo.get("forks_count") or 0)
                if stars < min_stars:
                    continue
                # Filter classic GitHub fake-star spam (hundreds of stars with almost zero forks)
                if stars >= 200 and forks < 5:
                    continue
                url = (repo.get("html_url") or "").strip()
                canon = canonicalize_url(url)
                if not url or canon in seen_urls:
                    continue
                seen_urls.add(canon)

                full_name = repo.get("full_name") or repo.get("name") or ""
                desc = clean_html(repo.get("description") or "", max_len=500)
                if not desc:
                    continue
                title = f"{full_name}: {desc[:120]}"
                created_at = parse_iso_datetime(repo.get("created_at"))
                pushed_at = parse_iso_datetime(repo.get("pushed_at"))
                lang = repo.get("language") or ""

                items.append(
                    RawItem(
                        source_name="GitHub Search",
                        source_type="github",
                        title=title,
                        url=url,
                        canonical_url=canon,
                        summary=f"{desc} [Stars: {stars}, Forks: {forks}, Lang: {lang}]".strip(),
                        published_at=created_at or pushed_at,
                        lang="en",
                        domain_hint=q_cfg.get("domain_hint", "auto"),
                        source_weight=source_weight,
                        require_keyword_match=True,
                        is_hot_feed=False,
                        metrics={
                            "stars": stars,
                            "forks": forks,
                            "language": lang,
                            "pushed_at": repo.get("pushed_at", ""),
                        },
                        tags=[t for t in (repo.get("topics") or [])[:6]],
                    )
                )
    return items
