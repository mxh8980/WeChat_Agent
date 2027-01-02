from __future__ import annotations

from calendar import timegm
from datetime import datetime, timezone
from typing import Any

import feedparser

from intel_agent.collectors.base import build_http_client, canonicalize_url, clean_html
from intel_agent.models import RawItem


def _entry_published_at(entry: Any) -> datetime | None:
    for attr in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed = entry.get(attr)
        if parsed:
            try:
                return datetime.fromtimestamp(timegm(parsed), tz=timezone.utc)
            except Exception:
                continue
    return None


def fetch_rss_feed(
    feed_cfg: dict[str, Any],
    *,
    proxy: str = "",
    verify_ssl: bool = True,
    max_entries: int = 40,
) -> list[RawItem]:
    name = feed_cfg["name"]
    url = feed_cfg["url"]
    with build_http_client(timeout=18.0, proxy=proxy, verify_ssl=verify_ssl) as client:
        resp = client.get(url)
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)

    if getattr(parsed, "bozo", False) and not parsed.entries:
        raise ValueError(f"RSS parse failed for {name}: {getattr(parsed, 'bozo_exception', 'invalid XML')}")

    items: list[RawItem] = []
    for entry in parsed.entries[:max_entries]:
        title = clean_html(entry.get("title", ""), max_len=240)
        link = (entry.get("link") or "").strip()
        if not title or not link:
            continue

        raw_summary = ""
        if entry.get("summary"):
            raw_summary = entry.get("summary", "")
        elif entry.get("content"):
            content_list = entry.get("content") or []
            if content_list and isinstance(content_list[0], dict):
                raw_summary = content_list[0].get("value", "")

        summary = clean_html(raw_summary, max_len=700)
        published_at = _entry_published_at(entry)
        tags = [
            clean_html(t.get("term", ""), max_len=40)
            for t in (entry.get("tags") or [])
            if isinstance(t, dict) and t.get("term")
        ][:8]

        items.append(
            RawItem(
                source_name=name,
                source_type="rss",
                title=title,
                url=link,
                canonical_url=canonicalize_url(link),
                summary=summary,
                published_at=published_at,
                lang=feed_cfg.get("lang", "en"),
                domain_hint=feed_cfg.get("domain_hint", "auto"),
                source_weight=float(feed_cfg.get("source_weight", 1.0)),
                require_keyword_match=bool(feed_cfg.get("require_keyword_match", False)),
                is_hot_feed=bool(feed_cfg.get("is_hot_feed", False)),
                tags=tags,
            )
        )
    return items
