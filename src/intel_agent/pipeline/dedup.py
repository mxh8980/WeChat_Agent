from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher

from intel_agent.models import DomainKey, RawItem, ScoredItem

_NORM_RE = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)


def normalize_title(title: str) -> str:
    cleaned = _NORM_RE.sub(" ", title.lower()).strip()
    return re.sub(r"\s+", " ", cleaned)


def title_fingerprint(title: str, canonical_url: str = "") -> str:
    norm = normalize_title(title)
    base = norm if len(norm) >= 10 else f"{norm}|{canonical_url}"
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]


def _char_bigrams(norm: str) -> set[str]:
    compact = norm.replace(" ", "")
    if len(compact) < 2:
        return {compact} if compact else set()
    return {compact[i : i + 2] for i in range(len(compact) - 1)}


def title_similarity(
    a: str,
    b: str,
    *,
    norm_a: str | None = None,
    norm_b: str | None = None,
    bg_a: set[str] | None = None,
    bg_b: set[str] | None = None,
) -> float:
    na = norm_a if norm_a is not None else normalize_title(a)
    nb = norm_b if norm_b is not None else normalize_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0

    # Fast bigram overlap prefilter: avoids expensive SequenceMatcher on obviously unrelated titles
    ba = bg_a if bg_a is not None else _char_bigrams(na)
    bb = bg_b if bg_b is not None else _char_bigrams(nb)
    if not ba or not bb:
        return 0.0
    overlap = len(ba & bb) / max(1, min(len(ba), len(bb)))
    if overlap < 0.35:
        return overlap * 0.5

    tokens_a = set(na.split())
    tokens_b = set(nb.split())
    jaccard = len(tokens_a & tokens_b) / max(1, len(tokens_a | tokens_b))
    seq = SequenceMatcher(None, na, nb).ratio()
    return max(jaccard, seq)


def _merge_metrics(primary: dict, secondary: dict) -> dict:
    merged = dict(primary)
    for k, v in secondary.items():
        if isinstance(v, (int, float)):
            prev = merged.get(k, 0)
            merged[k] = max(prev, v) if isinstance(prev, (int, float)) else v
        elif k not in merged and v:
            merged[k] = v
    return merged


def deduplicate_and_cluster(
    classified: list[tuple[RawItem, DomainKey, float, list[str]]],
    *,
    recent_fps: set[str],
    recent_urls: set[str],
    recent_titles: list[str],
    similarity_threshold: float = 0.72,
) -> list[ScoredItem]:
    """
    1. Drop items already pushed within the dedup memory window.
    2. Merge same-day duplicate/multi-source items into clusters so multi-source
       coverage becomes an objective heat signal (`cluster_count`).
    """
    clusters: list[ScoredItem] = []
    cluster_meta: list[tuple[str, set[str]]] = []
    seen_urls: dict[str, int] = {}

    recent_meta = [
        (normalize_title(t), _char_bigrams(normalize_title(t)))
        for t in recent_titles
    ]

    for item, domain, conf, hits in classified:
        fp = title_fingerprint(item.title, item.canonical_url)
        na = normalize_title(item.title)
        ba = _char_bigrams(na)

        # Cross-day memory check
        if fp in recent_fps or (item.canonical_url and item.canonical_url in recent_urls):
            continue
        if any(
            title_similarity(
                item.title, old_title, norm_a=na, norm_b=nb, bg_a=ba, bg_b=bb
            )
            >= similarity_threshold
            for old_title, (nb, bb) in zip(recent_titles, recent_meta)
        ):
            continue

        # Intra-day URL exact match
        match_idx: int | None = None
        if item.canonical_url and item.canonical_url in seen_urls:
            match_idx = seen_urls[item.canonical_url]
        else:
            # Intra-day title similarity match across clusters
            for idx, (existing, (nb, bb)) in enumerate(zip(clusters, cluster_meta)):
                if (
                    title_similarity(
                        item.title,
                        existing.item.title,
                        norm_a=na,
                        norm_b=nb,
                        bg_a=ba,
                        bg_b=bb,
                    )
                    >= similarity_threshold
                ):
                    match_idx = idx
                    break

        if match_idx is None:
            scored = ScoredItem(
                item=item,
                domain=domain,
                domain_confidence=conf,
                cluster_count=1,
                related_sources=[item.source_name],
                fingerprint=fp,
                matched_keywords=hits,
            )
            clusters.append(scored)
            cluster_meta.append((na, ba))
            if item.canonical_url:
                seen_urls[item.canonical_url] = len(clusters) - 1
        else:
            existing = clusters[match_idx]
            if item.source_name not in existing.related_sources:
                existing.related_sources.append(item.source_name)
                existing.cluster_count = len(existing.related_sources)

            # Prefer the representative with higher source weight or richer summary
            prefer_new = (item.source_weight > existing.item.source_weight) or (
                item.source_weight == existing.item.source_weight
                and len(item.summary) > len(existing.item.summary) + 60
            )
            merged_metrics = _merge_metrics(existing.item.metrics, item.metrics)
            if prefer_new:
                new_item = item.model_copy(update={"metrics": merged_metrics})
                existing.item = new_item
                if conf > existing.domain_confidence:
                    existing.domain = domain
                    existing.domain_confidence = conf
            else:
                existing.item = existing.item.model_copy(update={"metrics": merged_metrics})

            for kw in hits:
                if kw not in existing.matched_keywords and len(existing.matched_keywords) < 10:
                    existing.matched_keywords.append(kw)

    return clusters
