from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from intel_agent.collectors.base import (
    build_http_client,
    canonicalize_url,
    clean_html,
    parse_iso_datetime,
)
from intel_agent.models import RawItem

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def fetch_arxiv(
    cfg: dict[str, Any],
    *,
    proxy: str = "",
    verify_ssl: bool = True,
) -> list[RawItem]:
    if not cfg.get("enabled", True):
        return []

    source_weight = float(cfg.get("source_weight", 1.10))
    items: list[RawItem] = []
    seen_urls: set[str] = set()

    with build_http_client(timeout=20.0, proxy=proxy, verify_ssl=verify_ssl) as client:
        for q_cfg in cfg.get("queries", []):
            cat = q_cfg["category"]
            terms = q_cfg.get("terms") or []
            if terms:
                expr_parts = [f'all:"{t}"' if " " in t else f"all:{t}" for t in terms]
                search_query = f"cat:{cat} AND (" + " OR ".join(expr_parts) + ")"
            else:
                search_query = f"cat:{cat}"
            params = {
                "search_query": search_query,
                "start": 0,
                "max_results": int(q_cfg.get("max_results", 15)),
                "sortBy": "submittedDate",
                "sortOrder": "descending",
            }
            resp = client.get(ARXIV_API_URL, params=params)
            resp.raise_for_status()
            root = ET.fromstring(resp.content)

            for entry in root.findall("atom:entry", ATOM_NS):
                raw_id = (entry.findtext("atom:id", "", ATOM_NS) or "").strip()
                title = clean_html(entry.findtext("atom:title", "", ATOM_NS) or "", max_len=240)
                summary = clean_html(entry.findtext("atom:summary", "", ATOM_NS) or "", max_len=700)
                published = parse_iso_datetime(entry.findtext("atom:published", "", ATOM_NS))
                if not raw_id or not title:
                    continue

                canon = canonicalize_url(raw_id)
                if canon in seen_urls:
                    continue
                seen_urls.add(canon)

                categories = [
                    c.attrib.get("term", "")
                    for c in entry.findall("atom:category", ATOM_NS)
                    if c.attrib.get("term")
                ][:5]

                items.append(
                    RawItem(
                        source_name=f"arXiv ({cat})",
                        source_type="arxiv",
                        title=title,
                        url=raw_id,
                        canonical_url=canon,
                        summary=summary,
                        published_at=published,
                        lang="en",
                        domain_hint=q_cfg.get("domain_hint", "auto"),
                        source_weight=source_weight,
                        require_keyword_match=False,
                        tags=categories,
                    )
                )
    return items
