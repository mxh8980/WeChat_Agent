from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from types import SimpleNamespace

import httpx
import pytest
from openai import APITimeoutError, BadRequestError

from intel_agent.channels.wecom import _chunk_utf8
from intel_agent.collectors.base import canonicalize_url
from intel_agent.config import load_config
from intel_agent.models import PipelineStats, RawItem, ScoredItem
from intel_agent.pipeline.analyzer import (
    _chat_json,
    _extract_json,
    _normalize_action,
    _normalize_maturity,
    _synthesize_executive_with_llm,
    build_daily_report,
)
from intel_agent.reporting import (
    render_wechat_html,
    render_wechat_markdown,
    write_full_reports,
)


def test_strict_quality_gating_and_report_rendering(tmp_path: Path):
    cfg = load_config()
    cfg.output.markdown_dir = tmp_path / "reports"
    cfg.output.html_dir = tmp_path / "docs" / "reports"
    cfg.output.site_root = tmp_path / "docs"
    cfg.output.snapshots_dir = tmp_path / "snapshots"
    cfg.env.report_base_url = "https://demo.github.io/intel"

    now = datetime.now(timezone.utc)
    high_ai = ScoredItem(
        item=RawItem(
            source_name="OpenAI News",
            source_type="rss",
            title="Major multimodal reasoning model launched",
            url="https://openai.com/news/model",
            canonical_url=canonicalize_url("https://openai.com/news/model"),
            summary="Significant improvement on reasoning benchmarks with lower latency.",
            published_at=now - timedelta(hours=3),
            source_weight=1.5,
            metrics={"heat_evidence": "2 个信源交叉报道 · 3h 内发布"},
        ),
        domain="ai",
        rule_score=78.0,
        signal_tag="最新·热门",
        fingerprint="fp_ai_1",
        cluster_count=2,
    )
    low_embodied = ScoredItem(
        item=RawItem(
            source_name="Generic Blog",
            source_type="rss",
            title="Minor robotics note",
            url="https://example.com/minor",
            canonical_url=canonicalize_url("https://example.com/minor"),
            summary="Short low-signal note.",
            published_at=now - timedelta(hours=40),
            source_weight=0.8,
        ),
        domain="embodied",
        rule_score=30.0,  # Fallback est_quality = 4.5 + 1.8 = 6.3 < 7.0 -> MUST be filtered out!
        signal_tag="最新",
        fingerprint="fp_emb_low",
    )

    stats = PipelineStats(
        total_collected=20,
        after_dedup=12,
        after_domain_filter=2,
        candidates_sent_to_llm=2,
        per_domain_candidates={"ai": 1, "embodied": 1},
    )

    report = build_daily_report(
        {"ai": [high_ai], "embodied": [low_embodied]},
        stats,
        cfg,
        report_date="2026-12-30",
        use_llm=False,
    )

    # Strict "宁缺毋滥": high_ai kept, low_embodied rejected (NOT padded!)
    assert len(report.domains["ai"]) == 1
    assert report.domains["ai"][0].code == "A1"
    assert len(report.domains["embodied"]) == 0
    assert report.stats.final_selected == 1

    md_brief = render_wechat_markdown(report, cfg)
    html_brief = render_wechat_html(report, cfg)
    assert "A1" in md_brief
    assert "Agent 智能体" not in md_brief
    assert "https://demo.github.io/intel/reports/2026-12-30.html" in md_brief
    assert "今日 Top 3 必看" in html_brief

    files = write_full_reports(
        report,
        cfg,
        archive_summaries=[
            {
                "report_date": "2026-12-30",
                "final_selected": 1,
                "per_domain_selected": {"ai": 1, "embodied": 0},
                "executive_summary": report.executive_summary,
            }
        ],
    )
    assert files["html"].exists()
    assert files["markdown"].exists()
    assert files["index"].exists()
    html_text = files["html"].read_text(encoding="utf-8")
    assert "A1" in html_text
    assert "关键数据与硬指标" in html_text
    assert "落地瓶颈与风险" in html_text
    assert "商业机会与产业链环节" in html_text
    assert "仅看重点跟进" in html_text
    assert "竞品信号" not in html_text
    assert "内容素材角度" not in html_text


def test_maturity_and_action_normalization():
    assert _normalize_maturity("论文") == "论文概念"
    assert _normalize_maturity("lab demo") == "实验室Demo"
    assert _normalize_maturity("开源项目") == "开源可用"
    assert _normalize_maturity("小批量交付试点") == "小批量试点"
    assert _normalize_maturity("量产商用") == "规模商用"
    assert _normalize_action("重点跟进", 7.5) == "重点跟进"
    assert _normalize_action("未知", 8.8) == "重点跟进"
    assert _normalize_action("仅作了解", 7.2) == "仅作了解"


def test_wecom_utf8_chunking():
    long_text = "\n".join([f"第{i}条：这是一段用于测试企业微信 2048 字节分段发送的中文情报摘要内容。" for i in range(60)])
    chunks = _chunk_utf8(long_text, max_bytes=1900)
    assert len(chunks) >= 2
    for chunk in chunks:
        assert len(chunk.encode("utf-8")) <= 1900


def test_chat_json_streams_and_downgrades_only_on_bad_request():
    seen_kwargs: list[dict] = []

    class FakeCompletions:
        def create(self, **kwargs):
            seen_kwargs.append(kwargs)
            if "extra_body" in kwargs:
                req = httpx.Request("POST", "https://example.com/v1/chat/completions")
                resp = httpx.Response(400, request=req)
                raise BadRequestError("unsupported extra_body", response=resp, body=None)
            return iter(
                [
                    SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content='{"ok": '))]),
                    SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="true}"))]),
                ]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    data = _chat_json(fake_client, model="m", system="s", user="u", label="test")
    assert data == {"ok": True}
    assert len(seen_kwargs) == 2
    assert seen_kwargs[0]["stream"] is True

    # Timeout must NOT trigger multiple fallback variants
    timeout_calls = 0

    class TimeoutCompletions:
        def create(self, **kwargs):
            nonlocal timeout_calls
            timeout_calls += 1
            raise APITimeoutError(request=httpx.Request("POST", "https://example.com/v1/chat/completions"))

    timeout_client = SimpleNamespace(chat=SimpleNamespace(completions=TimeoutCompletions()))
    with pytest.raises(APITimeoutError):
        _chat_json(timeout_client, model="m", system="s", user="u", label="timeout")
    assert timeout_calls == 1


def test_extract_json_handles_extra_data_and_split_objects():
    # Split top-level dicts (exact pattern that triggered Extra data in executive_synthesis)
    split_exec = (
        '{"executive_summary": "今日三大方向均有更新。"}\n'
        '{"cross_domain_trend": "Agent 与具身控制加速融合。"}\n'
        '{"top_picks": [{"code": "A1", "why_must_read": "核心发布"}]}'
    )
    parsed_exec = _extract_json(split_exec)
    assert parsed_exec["executive_summary"] == "今日三大方向均有更新。"
    assert parsed_exec["cross_domain_trend"] == "Agent 与具身控制加速融合。"
    assert parsed_exec["top_picks"][0]["code"] == "A1"

    # Sequential per-item dicts (exact pattern that triggered Extra data in domain:ai)
    per_item = (
        '{"candidate_id": 1, "quality_score": 8.5, "title_zh": "项目一"}\n'
        '{"candidate_id": 2, "quality_score": 8.0, "title_zh": "项目二"}'
    )
    parsed_items = _extract_json(per_item)
    assert len(parsed_items["selected_items"]) == 2
    assert parsed_items["selected_items"][1]["candidate_id"] == 2

    # Valid JSON followed by stray trailing braces/text
    trailing = '{"selected_items": [{"candidate_id": 3}]}\n注：{补充说明}'
    parsed_trailing = _extract_json(trailing)
    assert parsed_trailing["selected_items"][0]["candidate_id"] == 3


def test_executive_synthesis_never_returns_blank_when_llm_omits_fields():
    from intel_agent.models import AnalyzedItem

    cfg = load_config()
    sample = AnalyzedItem(
        code="A1",
        domain="ai",
        domain_name="AI 与大模型",
        signal_tag="最新",
        maturity_stage="规模商用",
        action_level="重点跟进",
        title_zh="新一代推理模型显著降本",
        original_title="New reasoning model",
        url="https://example.com/a1",
        source_name="TechCrunch AI",
        published_at="2027-01-02 10:00",
        quality_score=8.8,
        rule_score=80.0,
        heat_evidence="5h 内发布",
        one_liner="推理成本下降 60%，加速企业部署。",
        core_facts="发布新版本推理模型。",
        key_metrics="成本下降 60%",
        bottleneck_and_risk="高并发延迟待验证",
        business_opportunity="利好下游应用商",
    )

    class EmptyJsonCompletions:
        def create(self, **kwargs):
            return iter(
                [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content='{"unexpected": 1}'))])]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=EmptyJsonCompletions()))
    summary, trend, picks = _synthesize_executive_with_llm(
        fake_client,
        {"ai": [sample], "embodied": []},
        cfg,
    )
    assert summary != ""
    assert trend != ""
    assert len(picks) == 1
    assert picks[0].code == "A1"
