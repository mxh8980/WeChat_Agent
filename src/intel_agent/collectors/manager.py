from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from intel_agent.collectors.arxiv import fetch_arxiv
from intel_agent.collectors.github import fetch_github_search
from intel_agent.collectors.hackernews import fetch_hackernews
from intel_agent.collectors.huggingface import fetch_huggingface_papers
from intel_agent.collectors.rss import fetch_rss_feed
from intel_agent.config import AppConfig
from intel_agent.models import RawItem

logger = logging.getLogger(__name__)


def collect_all(
    cfg: AppConfig, *, max_workers: int = 8
) -> tuple[list[RawItem], dict[str, dict[str, Any]]]:
    """Run all configured free public sources concurrently with per-source fault isolation."""
    proxy = cfg.env.http_proxy
    verify_ssl = cfg.env.http_verify_ssl
    tasks: list[tuple[str, Callable[[], list[RawItem]]]] = []

    for feed_cfg in cfg.sources.get("rss_feeds", []):
        name = f"RSS:{feed_cfg['name']}"
        tasks.append(
            (
                name,
                lambda f=feed_cfg: fetch_rss_feed(f, proxy=proxy, verify_ssl=verify_ssl),
            )
        )

    api_cfg = cfg.sources.get("api_sources", {})
    if api_cfg.get("hackernews", {}).get("enabled", True):
        tasks.append(
            (
                "API:HackerNews",
                lambda: fetch_hackernews(
                    api_cfg["hackernews"], proxy=proxy, verify_ssl=verify_ssl
                ),
            )
        )
    if api_cfg.get("huggingface_papers", {}).get("enabled", True):
        tasks.append(
            (
                "API:HuggingFacePapers",
                lambda: fetch_huggingface_papers(
                    api_cfg["huggingface_papers"], proxy=proxy, verify_ssl=verify_ssl
                ),
            )
        )
    if api_cfg.get("arxiv", {}).get("enabled", True):
        tasks.append(
            (
                "API:arXiv",
                lambda: fetch_arxiv(api_cfg["arxiv"], proxy=proxy, verify_ssl=verify_ssl),
            )
        )
    if api_cfg.get("github_search", {}).get("enabled", True):
        tasks.append(
            (
                "API:GitHubSearch",
                lambda: fetch_github_search(
                    api_cfg["github_search"],
                    github_token=cfg.env.github_token,
                    proxy=proxy,
                    verify_ssl=verify_ssl,
                ),
            )
        )

    all_items: list[RawItem] = []
    source_stats: dict[str, dict[str, Any]] = {}

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {pool.submit(fn): name for name, fn in tasks}
        for future in as_completed(future_map):
            name = future_map[future]
            try:
                batch = future.result()
                all_items.extend(batch)
                source_stats[name] = {"status": "ok", "count": len(batch)}
                logger.info("Collected %d items from %s", len(batch), name)
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {str(exc)[:140]}"
                source_stats[name] = {"status": "error", "count": 0, "error": err_msg}
                logger.warning("Source %s failed: %s", name, err_msg)

    return all_items, dict(sorted(source_stats.items()))
