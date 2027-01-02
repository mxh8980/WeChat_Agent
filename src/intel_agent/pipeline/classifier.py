from __future__ import annotations

import re
from functools import lru_cache

from intel_agent.config import AppConfig
from intel_agent.models import DomainKey, RawItem

_ASCII_WORD_RE = re.compile(r"^[a-z0-9\-\+\. ]+$")


@lru_cache(maxsize=512)
def _compile_keyword(kw: str) -> re.Pattern[str] | None:
    stripped = kw.strip().lower()
    if not stripped:
        return None
    if _ASCII_WORD_RE.match(stripped):
        # Use word boundaries for ASCII terms to prevent e.g. 'agent' matching 'management'
        return re.compile(rf"(?<![a-z0-9]){re.escape(stripped)}(?![a-z0-9])", re.IGNORECASE)
    return None


def _contains_keyword(text: str, kw: str) -> bool:
    pat = _compile_keyword(kw)
    if pat is not None:
        return pat.search(text) is not None
    return kw in text


def classify_item(
    item: RawItem, cfg: AppConfig
) -> tuple[DomainKey, float, list[str]] | None:
    """Assign each RawItem to at most one primary domain, or drop if noisy/irrelevant."""
    title_l = item.title.lower()
    body_l = f"{item.summary} {' '.join(item.tags)}".lower()
    full_l = f"{title_l} {body_l}"

    for noise in cfg.noise_keywords:
        if _contains_keyword(full_l, noise):
            return None

    scores: dict[str, float] = {}
    matched: dict[str, list[str]] = {}

    for key, dcfg in cfg.domains.items():
        score = 0.0
        hits: list[str] = []

        for kw in dcfg.strong_keywords:
            in_title = _contains_keyword(title_l, kw)
            in_body = _contains_keyword(body_l, kw)
            if in_title:
                score += 3.5
                hits.append(kw.strip())
            elif in_body:
                score += 2.0
                hits.append(kw.strip())

        for kw in dcfg.normal_keywords:
            in_title = _contains_keyword(title_l, kw)
            in_body = _contains_keyword(body_l, kw)
            if in_title:
                score += 1.5
                hits.append(kw.strip())
            elif in_body:
                score += 0.8
                hits.append(kw.strip())

        scores[key] = score
        matched[key] = hits[:8]

    raw_best_key = max(scores, key=lambda k: scores[k])
    raw_best_score = scores[raw_best_key]

    # Strict gate for general tech feeds so non-AI/non-Agent/non-Embodied news is discarded
    if item.require_keyword_match and raw_best_score < 1.5:
        return None

    # Apply mild source affinity bonus when a vertical feed hints a domain,
    # while allowing explicit stronger cross-domain signals to override (e.g., OpenAI Agent -> agent).
    hint = item.domain_hint
    effective = dict(scores)
    if hint in effective:
        effective[hint] += 2.0

    best_key = max(effective, key=lambda k: effective[k])
    best_effective = effective[best_key]

    if best_effective <= 0.0:
        if hint in cfg.domains and not item.require_keyword_match:
            best_key = hint
            best_effective = 1.5
        else:
            return None

    # Slight tie-break priority: embodied > ai (more specific domain wins ties)
    specificity_order = ("embodied", "ai")
    for spec_key in specificity_order:
        if spec_key in effective and effective[spec_key] == best_effective:
            best_key = spec_key
            break

    return best_key, round(best_effective, 2), matched.get(best_key, [])


def classify_items(
    items: list[RawItem], cfg: AppConfig
) -> list[tuple[RawItem, DomainKey, float, list[str]]]:
    classified: list[tuple[RawItem, DomainKey, float, list[str]]] = []
    for item in items:
        res = classify_item(item, cfg)
        if res is None:
            continue
        domain, conf, hits = res
        classified.append((item, domain, conf, hits))
    return classified
