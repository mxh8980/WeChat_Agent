from __future__ import annotations

from datetime import datetime, timedelta, timezone

from intel_agent.collectors.base import canonicalize_url
from intel_agent.config import load_config
from intel_agent.models import RawItem
from intel_agent.pipeline import (
    classify_items,
    deduplicate_and_cluster,
    rank_and_select_candidates,
)


def _make_item(**overrides) -> RawItem:
    base = dict(
        source_name="TechCrunch AI",
        source_type="rss",
        title="Default AI News",
        url="https://example.com/news/1?utm_source=twitter",
        summary="",
        published_at=datetime.now(timezone.utc) - timedelta(hours=6),
        domain_hint="auto",
        source_weight=1.3,
        require_keyword_match=False,
        metrics={},
    )
    base.update(overrides)
    base["canonical_url"] = canonicalize_url(base["url"])
    return RawItem(**base)


def test_classifier_domain_routing_and_word_boundaries():
    cfg = load_config()
    assert list(cfg.domains.keys()) == ["ai", "embodied"]
    assert cfg.domains["ai"].code_prefix == "A"
    assert cfg.domains["embodied"].code_prefix == "B"

    items = [
        _make_item(
            title="Unitree unveils new humanoid robot with dexterous hand and VLA model",
            domain_hint="auto",
        ),
        _make_item(
            title="DeepSeek releases open-source reasoning LLM with lower inference cost",
            domain_hint="auto",
        ),
        # Must NOT match unrelated general tech news on a keyword-gated feed
        _make_item(
            title="Enterprise project management software raises Series A",
            require_keyword_match=True,
        ),
        # Must be rejected by noise filter
        _make_item(
            title="大模型工程师高薪招聘内推",
            domain_hint="ai",
        ),
    ]

    classified = classify_items(items, cfg)
    mapping = {item.title: domain for item, domain, _, _ in classified}

    assert mapping["Unitree unveils new humanoid robot with dexterous hand and VLA model"] == "embodied"
    assert mapping["DeepSeek releases open-source reasoning LLM with lower inference cost"] == "ai"
    assert "Enterprise project management software raises Series A" not in mapping
    assert "大模型工程师高薪招聘内推" not in mapping


def test_dedup_cross_day_and_intraday_clustering():
    cfg = load_config()
    now = datetime.now(timezone.utc)

    items = [
        _make_item(
            source_name="OpenAI News",
            title="OpenAI releases new multimodal reasoning foundation model",
            url="https://openai.com/blog/reasoning-model?utm_medium=rss",
            source_weight=1.5,
            published_at=now - timedelta(hours=4),
        ),
        _make_item(
            source_name="Hacker News",
            title="OpenAI releases new multimodal reasoning foundation model",
            url="https://openai.com/blog/reasoning-model",
            source_weight=1.35,
            metrics={"points": 320, "comments": 140},
            published_at=now - timedelta(hours=3),
        ),
        _make_item(
            source_name="TechCrunch AI",
            title="Already pushed yesterday humanoid news",
            url="https://example.com/old-pushed",
            published_at=now - timedelta(hours=10),
        ),
    ]

    classified = classify_items(items, cfg)
    clusters = deduplicate_and_cluster(
        classified,
        recent_fps=set(),
        recent_urls={canonicalize_url("https://example.com/old-pushed")},
        recent_titles=[],
    )

    assert len(clusters) == 1
    c = clusters[0]
    assert c.domain == "ai"
    assert c.cluster_count == 2
    assert c.item.metrics["points"] == 320
    assert c.item.source_name == "OpenAI News"

    candidates, passed = rank_and_select_candidates(clusters, cfg, now=now)
    assert passed == 1
    assert len(candidates["ai"]) == 1
    assert candidates["ai"][0].signal_tag == "最新·热门"
    assert candidates["ai"][0].heat_score >= 60.0
