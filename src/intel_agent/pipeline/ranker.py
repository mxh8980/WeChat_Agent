from __future__ import annotations

import math
from datetime import datetime, timezone

from intel_agent.config import AppConfig
from intel_agent.models import DOMAIN_ORDER, DomainKey, ScoredItem, SignalTag


def _compute_age_hours(scored: ScoredItem, now: datetime) -> float | None:
    item = scored.item
    if item.is_hot_feed and item.published_at is None:
        return 6.0
    if item.published_at is None:
        return None
    dt = item.published_at
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (now - dt).total_seconds() / 3600.0)


def _freshness_score(age_hours: float | None) -> float:
    if age_hours is None:
        return 50.0
    if age_hours <= 12:
        return 100.0 - age_hours * 0.4
    if age_hours <= 24:
        return 95.0 - (age_hours - 12) * 1.1
    if age_hours <= 48:
        return 82.0 - (age_hours - 24) * 0.85
    if age_hours <= 96:
        return 61.6 - (age_hours - 48) * 0.55
    if age_hours <= 168:
        return max(10.0, 35.2 - (age_hours - 96) * 0.35)
    return 0.0


def _heat_score(scored: ScoredItem) -> float:
    item = scored.item
    m = item.metrics
    score = 0.0

    # 1. Objective community engagement signals
    points = float(m.get("points") or 0)
    comments = float(m.get("comments") or 0)
    upvotes = float(m.get("upvotes") or 0)
    stars = float(m.get("stars") or 0)

    if points > 0:
        score += min(50.0, math.log1p(points) * 9.5)
    if comments > 0:
        score += min(18.0, math.log1p(comments) * 4.0)
    if upvotes > 0:
        score += min(52.0, math.log1p(upvotes) * 11.5)
    if stars > 0:
        score += min(42.0, math.log1p(stars) * 4.5)

    # 2. Daily trending feed bonus (e.g. GitHub Trending)
    if item.is_hot_feed:
        score += 28.0

    # 3. Cross-source coverage clustering (strongest news heat indicator)
    if scored.cluster_count > 1:
        score += min(55.0, (scored.cluster_count - 1) * 24.0)

    # 4. Primary frontier lab / top vertical media baseline
    if item.source_weight >= 1.45:
        score += 26.0
    elif item.source_weight >= 1.30:
        score += 18.0
    elif item.source_weight >= 1.15:
        score += 10.0

    return round(min(100.0, score), 2)


def _authority_score(scored: ScoredItem) -> float:
    weight_part = min(60.0, scored.item.source_weight * 38.0)
    rel_part = min(40.0, scored.domain_confidence * 4.5)
    return round(min(100.0, weight_part + rel_part), 2)


def format_heat_evidence(scored: ScoredItem, age_hours: float | None) -> str:
    parts: list[str] = []
    m = scored.item.metrics
    if m.get("points"):
        parts.append(f"HN {m['points']} pts / {m.get('comments', 0)} 评")
    if m.get("upvotes"):
        parts.append(f"HF {m['upvotes']} upvotes")
    if m.get("stars"):
        parts.append(f"GitHub {m['stars']}★")
    if scored.item.is_hot_feed and not m.get("stars"):
        parts.append("GitHub Trending 上榜")
    if scored.cluster_count > 1:
        parts.append(f"{scored.cluster_count} 个信源交叉报道")
    if age_hours is not None:
        if age_hours < 24:
            parts.append(f"{int(round(age_hours))}h 内发布")
        else:
            parts.append(f"{round(age_hours / 24, 1)} 天内发布")
    if not parts:
        parts.append(f"来源：{scored.item.source_name}")
    return " · ".join(parts)


def rank_and_select_candidates(
    clusters: list[ScoredItem],
    cfg: AppConfig,
    *,
    now: datetime | None = None,
) -> tuple[dict[DomainKey, list[ScoredItem]], int]:
    """
    Score all clustered items on Freshness, Heat, and Authority.
    Apply first-stage quality gate (`min_rule_score`) and select a balanced
    candidate pool per domain for LLM triage & deep analysis.
    """
    ref_now = now or datetime.now(timezone.utc)
    fcfg = cfg.filtering
    by_domain: dict[DomainKey, list[ScoredItem]] = {k: [] for k in DOMAIN_ORDER}
    passed_count = 0

    for scored in clusters:
        age_hours = _compute_age_hours(scored, ref_now)
        # Drop stale items beyond hot_window_hours unless it's an active daily trending feed
        if (
            age_hours is not None
            and age_hours > fcfg.hot_window_hours
            and not scored.item.is_hot_feed
        ):
            continue

        fresh = _freshness_score(age_hours)
        heat = _heat_score(scored)
        auth = _authority_score(scored)
        rule_score = round(0.34 * fresh + 0.36 * heat + 0.30 * auth, 2)

        is_latest = age_hours is None or age_hours <= fcfg.latest_window_hours
        is_hot = heat >= 45.0 or scored.cluster_count >= 2 or scored.item.is_hot_feed

        # Items older than latest_window_hours must genuinely be hot to survive
        if not is_latest and not is_hot:
            continue

        if rule_score < fcfg.min_rule_score:
            continue

        tag: SignalTag
        if is_latest and is_hot:
            tag = "最新·热门"
        elif is_hot:
            tag = "热门"
        else:
            tag = "最新"

        scored.freshness_score = round(fresh, 2)
        scored.heat_score = heat
        scored.authority_score = auth
        scored.rule_score = rule_score
        scored.signal_tag = tag
        scored.item.metrics["heat_evidence"] = format_heat_evidence(scored, age_hours)
        by_domain[scored.domain].append(scored)
        passed_count += 1

    # Balance latest vs hot AND enforce per-source diversity cap so no single source dominates
    pool_limit = fcfg.llm_candidate_pool_per_domain
    max_per_source = max(3, pool_limit // 4)
    selected: dict[DomainKey, list[ScoredItem]] = {k: [] for k in DOMAIN_ORDER}

    for dkey in DOMAIN_ORDER:
        items = sorted(by_domain[dkey], key=lambda x: x.rule_score, reverse=True)
        hot_bucket = [x for x in items if x.signal_tag in ("热门", "最新·热门")]
        latest_bucket = [x for x in items if x.signal_tag == "最新"]

        half = max(1, pool_limit // 2)
        picked: list[ScoredItem] = []
        picked_fps: set[str] = set()
        source_counts: dict[str, int] = {}

        def _try_add(x: ScoredItem, enforce_cap: bool = True) -> bool:
            if x.fingerprint in picked_fps:
                return False
            src = x.item.source_name
            if enforce_cap and source_counts.get(src, 0) >= max_per_source:
                return False
            picked.append(x)
            picked_fps.add(x.fingerprint)
            source_counts[src] = source_counts.get(src, 0) + 1
            return True

        for bucket, cap in ((hot_bucket, half), (latest_bucket, half)):
            added = 0
            for x in bucket:
                if added >= cap or len(picked) >= pool_limit:
                    break
                if _try_add(x, enforce_cap=True):
                    added += 1

        # Fill remaining slots respecting diversity cap first, then relax only if pool is still sparse
        for enforce in (True, False):
            for x in items:
                if len(picked) >= pool_limit:
                    break
                _try_add(x, enforce_cap=enforce)

        selected[dkey] = sorted(picked, key=lambda x: x.rule_score, reverse=True)

    return selected, passed_count
