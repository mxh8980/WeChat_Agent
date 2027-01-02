from __future__ import annotations

from html import escape
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from intel_agent.config import AppConfig
from intel_agent.models import DOMAIN_ORDER, DailyReport

_TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"


def _jinja_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(_TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def render_wechat_markdown(report: DailyReport, cfg: AppConfig) -> str:
    """Concise WeChat message: 精选摘要 + Top 3 必看 + 分类索引 + 完整报告链接."""
    st = report.stats
    sel = st.per_domain_selected
    mx = st.per_domain_max
    lines: list[str] = [
        f"# 每日情报简报 | {report.report_date}",
        f"> 采集 {st.total_collected} 条 → 去重 {st.after_dedup} 条 → 精选 **{st.final_selected}** 条（宁缺毋滥）",
        f"> AI {sel.get('ai', 0)}/{mx.get('ai', 10)} · 具身智能 {sel.get('embodied', 0)}/{mx.get('embodied', 10)}",
        "",
        "## 一、精选摘要",
        report.executive_summary,
    ]
    if report.cross_domain_trend:
        lines.append(f"**跨领域观察**：{report.cross_domain_trend}")

    if report.top_picks:
        lines.extend(["", "## 二、今日 Top 3 必看"])
        for i, pick in enumerate(report.top_picks, start=1):
            lines.append(
                f"{i}. **[{pick.code} · {pick.domain_short}] {pick.title_zh}**\n   - {pick.why_must_read}"
            )

    lines.extend(["", "## 三、分类索引"])
    for key in DOMAIN_ORDER:
        dcfg = cfg.domains[key]
        items = report.domains.get(key, [])
        lines.append(f"\n### {dcfg.code_prefix}. {dcfg.name}（{len(items)}/{dcfg.max_items}）")
        if not items:
            lines.append("- 今日无达标高价值条目（按阈值过滤）")
            continue
        for item in items:
            link_part = (
                f"{report.report_url}#{item.code}" if report.report_url else item.url
            )
            star = "★" if item.action_level == "重点跟进" else ""
            lines.append(
                f"- **{item.code}** `[{item.signal_tag}·{item.maturity_stage}]` {star}[{item.title_zh}]({link_part})（{item.quality_score:.1f}分）"
            )

    lines.append("")
    if report.report_url:
        lines.append(f"👉 **完整结构化报告（事实/硬指标/瓶颈/商业与产业链）**：[点击查看全文]({report.report_url})")
    else:
        lines.append(
            f"📁 本地完整报告：`docs/reports/{report.report_date}.html` / `reports/{report.report_date}.md`"
        )
    lines.append("💡 提示：本地可用 `intel-agent query \"看 B1\"` 展开单条；切换方案 A 后可在微信直接回复编号展开。")
    return "\n".join(lines)


def render_wechat_html(report: DailyReport, cfg: AppConfig) -> str:
    """Mobile-friendly inline HTML specifically for WxPusher / PushPlus in WeChat."""
    st = report.stats
    sel = st.per_domain_selected
    mx = st.per_domain_max
    parts: list[str] = [
        '<div style="font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#1f2328;line-height:1.6;font-size:14px;">',
        f'<h2 style="margin:0 0 6px;font-size:18px;">每日情报简报 · {escape(report.report_date)}</h2>',
        '<div style="background:#f6f8fa;border-radius:8px;padding:10px 12px;margin-bottom:14px;font-size:12px;color:#57606a;">'
        f"采集 {st.total_collected} → 去重 {st.after_dedup} → <strong>精选 {st.final_selected} 条</strong>（宁缺毋滥）<br/>"
        f"AI {sel.get('ai', 0)}/{mx.get('ai', 10)} · 具身智能 {sel.get('embodied', 0)}/{mx.get('embodied', 10)}"
        "</div>",
        '<h3 style="margin:14px 0 6px;font-size:15px;border-left:3px solid #0969da;padding-left:8px;">一、精选摘要</h3>',
        f'<p style="margin:0 0 8px;">{escape(report.executive_summary)}</p>',
    ]
    if report.cross_domain_trend:
        parts.append(
            f'<p style="margin:0 0 12px;color:#424a53;"><strong>跨领域观察：</strong>{escape(report.cross_domain_trend)}</p>'
        )

    if report.top_picks:
        parts.append(
            '<h3 style="margin:14px 0 8px;font-size:15px;border-left:3px solid #cf222e;padding-left:8px;">二、今日 Top 3 必看</h3>'
        )
        for i, pick in enumerate(report.top_picks, start=1):
            href = f"{report.report_url}#{pick.code}" if report.report_url else ""
            title_html = (
                f'<a href="{escape(href)}" style="color:#0969da;text-decoration:none;">{escape(pick.title_zh)}</a>'
                if href
                else escape(pick.title_zh)
            )
            parts.append(
                '<div style="background:#fff8f8;border:1px solid #ffdce0;border-radius:8px;padding:8px 10px;margin-bottom:8px;">'
                f'<div><strong>{i}. [{escape(pick.code)} · {escape(pick.domain_short)}]</strong> {title_html}</div>'
                f'<div style="font-size:13px;color:#57606a;margin-top:3px;">{escape(pick.why_must_read)}</div>'
                "</div>"
            )

    parts.append(
        '<h3 style="margin:14px 0 8px;font-size:15px;border-left:3px solid #1a7f37;padding-left:8px;">三、分类索引</h3>'
    )
    for key in DOMAIN_ORDER:
        dcfg = cfg.domains[key]
        items = report.domains.get(key, [])
        parts.append(
            f'<div style="font-weight:600;margin:10px 0 4px;">{escape(dcfg.code_prefix)}. {escape(dcfg.name)}（{len(items)}/{dcfg.max_items}）</div>'
        )
        if not items:
            parts.append('<div style="color:#6e7781;font-size:13px;">今日无达标高价值条目</div>')
            continue
        parts.append('<ul style="margin:4px 0 10px;padding-left:18px;">')
        for item in items:
            href = f"{report.report_url}#{item.code}" if report.report_url else item.url
            badge_bg = "#dafbe1" if item.signal_tag == "最新" else ("#ffebe9" if item.signal_tag == "热门" else "#ddf4ff")
            focus_mark = '<span style="color:#9a6700;font-weight:700;">★</span>' if item.action_level == "重点跟进" else ""
            parts.append(
                '<li style="margin-bottom:5px;">'
                f'<strong>{escape(item.code)}</strong> '
                f'<span style="background:{badge_bg};padding:1px 5px;border-radius:4px;font-size:11px;">{escape(item.signal_tag)}</span> '
                f'<span style="background:#eaeef2;padding:1px 5px;border-radius:4px;font-size:11px;">{escape(item.maturity_stage)}</span> '
                f'{focus_mark}<a href="{escape(href)}" style="color:#1f2328;text-decoration:none;">{escape(item.title_zh)}</a> '
                f'<span style="color:#6e7781;font-size:12px;">({item.quality_score:.1f}分)</span>'
                "</li>"
            )
        parts.append("</ul>")

    if report.report_url:
        parts.append(
            '<div style="margin-top:16px;text-align:center;">'
            f'<a href="{escape(report.report_url)}" style="display:inline-block;background:#0969da;color:#ffffff;padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:600;">查看完整报告（事实 / 硬指标 / 瓶颈 / 商业与产业链）</a>'
            "</div>"
        )
    parts.append("</div>")
    return "\n".join(parts)


def write_full_reports(
    report: DailyReport,
    cfg: AppConfig,
    archive_summaries: list[dict],
) -> dict[str, Path]:
    env = _jinja_env()

    cfg.output.markdown_dir.mkdir(parents=True, exist_ok=True)
    cfg.output.html_dir.mkdir(parents=True, exist_ok=True)
    cfg.output.site_root.mkdir(parents=True, exist_ok=True)
    cfg.output.snapshots_dir.mkdir(parents=True, exist_ok=True)

    domain_sections = [
        {
            "key": key,
            "cfg": cfg.domains[key],
            "entries": report.domains.get(key, []),
        }
        for key in DOMAIN_ORDER
    ]

    # 1. Markdown full report
    md_path = cfg.output.markdown_dir / f"{report.report_date}.md"
    md_tmpl = env.get_template("report.md.j2")
    md_path.write_text(
        md_tmpl.render(report=report, sections=domain_sections),
        encoding="utf-8",
    )

    # 2. Standalone mobile-first HTML report (for WeChat in-app browser & GitHub Pages)
    html_path = cfg.output.html_dir / f"{report.report_date}.html"
    html_tmpl = env.get_template("report.html.j2")
    html_path.write_text(
        html_tmpl.render(report=report, sections=domain_sections),
        encoding="utf-8",
    )

    # 3. Archive index.html and .nojekyll at site root (so GitHub Pages serves raw static HTML without Jekyll)
    (cfg.output.site_root / ".nojekyll").touch(exist_ok=True)
    index_path = cfg.output.site_root / "index.html"
    index_tmpl = env.get_template("index.html.j2")
    index_path.write_text(
        index_tmpl.render(
            latest_date=report.report_date,
            summaries=archive_summaries,
        ),
        encoding="utf-8",
    )

    # 4. JSON snapshot
    snap_path = cfg.output.snapshots_dir / f"{report.report_date}.json"
    snap_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    return {
        "markdown": md_path,
        "html": html_path,
        "index": index_path,
        "snapshot": snap_path,
    }
