from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from intel_agent.channels import PushResult, create_channel
from intel_agent.collectors import collect_all
from intel_agent.config import AppConfig
from intel_agent.models import DailyReport, PipelineStats
from intel_agent.pipeline import (
    classify_items,
    deduplicate_and_cluster,
    rank_and_select_candidates,
)
from intel_agent.pipeline.analyzer import build_daily_report
from intel_agent.reporting import (
    render_wechat_html,
    render_wechat_markdown,
    write_full_reports,
)
from intel_agent.storage import IntelDB
from intel_agent.timeutils import now_in_tz

logger = logging.getLogger(__name__)


@dataclass
class RunOutcome:
    report: DailyReport
    files: dict[str, Path]
    push_result: PushResult | None


def run_daily_pipeline(
    cfg: AppConfig,
    *,
    report_date: str | None = None,
    use_llm: bool = True,
    dry_run: bool = False,
    push_channel_override: str | None = None,
    skip_dedup_memory: bool = False,
) -> RunOutcome:
    target_date = report_date or now_in_tz(cfg.timezone).strftime("%Y-%m-%d")
    db = IntelDB(cfg.output.db_path)

    # 1. Collect from all free public sources concurrently
    raw_items, source_stats = collect_all(cfg)
    logger.info("Total collected: %d items across %d sources", len(raw_items), len(source_stats))

    # 2. Classify into AI / Agent / Embodied (drop noise & off-topic general news)
    classified = classify_items(raw_items, cfg)
    logger.info("After domain classification & noise filter: %d items", len(classified))

    # 3. Cross-day memory dedup + intra-day clustering
    if skip_dedup_memory:
        recent_fps, recent_urls, recent_titles = set(), set(), []
    else:
        recent_fps, recent_urls, recent_titles = db.get_recently_pushed(
            memory_days=cfg.filtering.dedup_memory_days
        )

    clusters = deduplicate_and_cluster(
        classified,
        recent_fps=recent_fps,
        recent_urls=recent_urls,
        recent_titles=recent_titles,
        similarity_threshold=cfg.filtering.title_similarity_threshold,
    )
    logger.info("After dedup & clustering: %d unique clusters", len(clusters))

    # 4. Quantitative Freshness & Heat ranking + rule quality gate
    candidates_by_domain, passed_rule_gate = rank_and_select_candidates(clusters, cfg)

    stats = PipelineStats(
        total_collected=len(raw_items),
        after_dedup=len(clusters),
        after_domain_filter=passed_rule_gate,
        candidates_sent_to_llm=sum(len(v) for v in candidates_by_domain.values()),
        per_domain_candidates={k: len(v) for k, v in candidates_by_domain.items()},
        source_stats=source_stats,
    )

    # 5. Autonomous LLM analysis with strict "宁缺毋滥" gating
    report = build_daily_report(
        candidates_by_domain,
        stats,
        cfg,
        report_date=target_date,
        use_llm=use_llm,
    )

    # 6. Persist to SQLite (only mark seen as pushed on non-dry-run)
    db.save_report(report, mark_pushed=not dry_run)
    archive_summaries = db.list_report_summaries(limit=30)

    # 7. Render full Markdown, mobile-first HTML, archive index, and JSON snapshot
    files = write_full_reports(report, cfg, archive_summaries)

    # 8. Deliver concise brief (精选摘要 + Top 3 必看 + 分类索引 + 完整链接) to WeChat
    md_brief = render_wechat_markdown(report, cfg)
    html_brief = render_wechat_html(report, cfg)
    sel = report.stats.per_domain_selected
    stats_line = (
        f"精选{report.stats.final_selected}条"
        f"（AI {sel.get('ai', 0)} / 具身 {sel.get('embodied', 0)}）"
    )
    title = f"每日情报 {report.report_date} | {stats_line}"

    top_picks_lines = [
        f"{i}. [{p.code}] {p.title_zh}"
        for i, p in enumerate(report.top_picks, start=1)
    ]
    index_preview_parts = []
    for key, label in (("ai", "AI"), ("embodied", "具身")):
        items = report.domains.get(key, [])
        if items:
            head = "、".join(f"{it.code} {it.title_zh[:14]}" for it in items[:2])
            index_preview_parts.append(f"{label}({len(items)}条)：{head}")
        else:
            index_preview_parts.append(f"{label}(0条)")

    extra_fields = {
        "stats": stats_line,
        "summary": report.executive_summary,
        "top_picks": "\n".join(top_picks_lines) if top_picks_lines else "今日无高分必看项",
        "index": "\n".join(index_preview_parts),
        "compact_body": (
            f"{stats_line}\n"
            f"摘要：{report.executive_summary[:140]}\n"
            f"Top3：\n" + "\n".join(top_picks_lines) + "\n"
            "点击此卡片查看全部结构化报告"
        ),
    }

    channel_name = "console" if dry_run else push_channel_override
    channel = create_channel(cfg, override=channel_name)
    push_result = channel.send(
        title=title,
        markdown_body=md_brief,
        html_body=html_brief,
        report_url=report.report_url,
        extra=extra_fields,
    )

    return RunOutcome(report=report, files=files, push_result=push_result)
