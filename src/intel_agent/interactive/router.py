from __future__ import annotations

import re

from intel_agent.config import AppConfig
from intel_agent.models import AnalyzedItem
from intel_agent.pipeline.analyzer import deep_dive_item_with_llm
from intel_agent.reporting.renderer import render_wechat_markdown
from intel_agent.storage.db import IntelDB

_CODE_RE = re.compile(r"\b([AB]\d{1,2})\b", re.IGNORECASE)


def format_item_card(item: AnalyzedItem, report_date: str) -> str:
    lines = [
        f"【{item.code} · {item.domain_name}】{item.title_zh}",
        f"日期：{report_date} | {item.signal_tag} | {item.maturity_stage} | {item.action_level} | 质量：{item.quality_score:.1f}/10",
        f"来源：{item.source_name}（{item.published_at}）",
        f"冷热证据：{item.heat_evidence}",
        "",
        f"1. 核心事实：{item.core_facts}",
        f"2. 关键数据与硬指标：{item.key_metrics}",
        f"3. 落地瓶颈与风险：{item.bottleneck_and_risk}",
        f"4. 商业机会与产业链环节：{item.business_opportunity}",
        "",
        f"原文链接：{item.url}",
    ]
    return "\n".join(lines)


def handle_command(
    raw_text: str,
    db: IntelDB,
    cfg: AppConfig,
    *,
    report_date: str | None = None,
) -> str:
    """
    Shared interactive router:
      - Works today via CLI (`intel-agent query "看 B3"`)
      - Drops directly into Phase A WeCom message callback webhook later.
    """
    text = (raw_text or "").strip()
    lower = text.lower()

    if not text or lower in {"help", "帮助", "?", "？"}:
        return (
            "可用指令：\n"
            "- 看 B1 / B1：展开该编号条目的完整分析卡片（A=AI，B=具身智能）\n"
            "- 深挖 A2 [具体问题]：调用大模型针对该条目做深度商业/技术拆解\n"
            "- 今日汇总：重新输出今日精选摘要与分类索引"
        )

    if any(k in text for k in ("汇总", "摘要", "日报", "总览")):
        report = db.get_report(report_date)
        if not report:
            return "数据库里还没有生成过日报，请先运行一次采集任务。"
        return render_wechat_markdown(report, cfg)

    m = _CODE_RE.search(text)
    if not m:
        return "未识别到条目编号（例如 A1 / B2）。回复「帮助」查看可用指令。"

    code = m.group(1).upper()
    target_date, item = db.get_item_by_code(code, report_date=report_date)
    if not target_date:
        return "数据库里还没有日报记录，请先运行一次采集任务。"
    if item is None:
        return f"在 {target_date} 的日报中未找到编号 {code}（当日该方向可能因宁缺毋滥策略条目较少）。"

    # Deep-dive actions
    if any(k in text for k in ("深挖", "分析", "商业", "机会", "风险")):
        return deep_dive_item_with_llm(
            item,
            f"请围绕用户指令深度拆解（含可落地路径与主要风险）：{text}",
            cfg,
        )

    # Default instant lookup (zero LLM latency)
    return format_item_card(item, target_date)
