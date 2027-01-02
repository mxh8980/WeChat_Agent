from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime

from openai import BadRequestError, OpenAI

from intel_agent.config import AppConfig, DomainConfig
from intel_agent.models import (
    DOMAIN_ORDER,
    ActionLevel,
    AnalyzedItem,
    DailyReport,
    DomainKey,
    MaturityStage,
    PipelineStats,
    ScoredItem,
    TopPick,
)
from intel_agent.timeutils import get_tz, now_in_tz

logger = logging.getLogger(__name__)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)
_VALID_MATURITY: tuple[MaturityStage, ...] = (
    "论文概念",
    "实验室Demo",
    "开源可用",
    "小批量试点",
    "规模商用",
)
_VALID_ACTION: tuple[ActionLevel, ...] = ("重点跟进", "持续观察", "仅作了解")


def _normalize_maturity(val: str | None) -> MaturityStage:
    s = str(val or "").strip()
    if s in _VALID_MATURITY:
        return s  # type: ignore[return-value]
    low = s.lower()
    if "论文" in s or "paper" in low or "概念" in s:
        return "论文概念"
    if "demo" in low or "实验室" in s or "原型" in s:
        return "实验室Demo"
    if "开源" in s or "open" in low:
        return "开源可用"
    if "试点" in s or "小批" in s or "pilot" in low:
        return "小批量试点"
    if "商用" in s or "量产" in s or "上线" in s or "prod" in low:
        return "规模商用"
    return "开源可用"


def _normalize_action(val: str | None, quality_score: float) -> ActionLevel:
    s = str(val or "").strip()
    if s in _VALID_ACTION:
        return s  # type: ignore[return-value]
    if "重点" in s or "跟进" in s or "必看" in s:
        return "重点跟进"
    if "了解" in s or "一般" in s:
        return "仅作了解"
    if quality_score >= 8.5:
        return "重点跟进"
    return "持续观察"


def _extract_json(text: str) -> dict:
    raw = text.strip()
    m = _JSON_BLOCK_RE.search(raw)
    if m:
        raw = m.group(1).strip()

    # Fast path: single valid JSON object
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, dict):
            return loaded
        if isinstance(loaded, list):
            return {"selected_items": loaded}
    except json.JSONDecodeError:
        pass

    # Robust path: decode one or more sequential JSON values (handles "Extra data",
    # trailing commentary, per-item JSONL dicts, or split top-level key dicts).
    decoder = json.JSONDecoder()
    objs: list[dict] = []
    pos = 0
    n = len(raw)
    while pos < n:
        next_obj = raw.find("{", pos)
        if next_obj == -1:
            break
        try:
            val, end = decoder.raw_decode(raw, next_obj)
            if isinstance(val, dict):
                objs.append(val)
            pos = end
        except json.JSONDecodeError:
            pos = next_obj + 1

    if not objs:
        raise json.JSONDecodeError("No valid JSON object found in LLM output", raw, 0)

    if len(objs) == 1:
        return objs[0]

    # Case 1: Model emitted a sequence of per-item dicts ({"candidate_id": ...})
    item_dicts = [o for o in objs if "candidate_id" in o]
    if item_dicts and not any("selected_items" in o for o in objs):
        return {"selected_items": item_dicts}

    # Case 2: Model split top-level fields across consecutive JSON objects -> merge them
    merged: dict = {}
    for o in objs:
        if "selected_items" in o and isinstance(o["selected_items"], list):
            merged.setdefault("selected_items", []).extend(o["selected_items"])
        else:
            merged.update(o)
    return merged


def _format_cst(dt: datetime | None, tz_name: str) -> str:
    if dt is None:
        return "时间未披露"
    try:
        return dt.astimezone(get_tz(tz_name)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return dt.strftime("%Y-%m-%d %H:%M UTC")


def _chat_json(client: OpenAI, *, model: str, system: str, user: str, label: str = "") -> dict:
    """
    Call chat completions using streaming so long structured JSON outputs
    never trigger HTTP read timeouts, and avoid blind retries on timeouts.
    """
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

    # Try fastest structured path first; only downgrade kwargs on HTTP 400 (unsupported param)
    attempts = [
        {
            "response_format": {"type": "json_object"},
            "extra_body": {"enable_thinking": False},
        },
        {
            "response_format": {"type": "json_object"},
        },
        {},
    ]

    last_err: Exception | None = None
    for idx, extra_kwargs in enumerate(attempts):
        started = time.monotonic()
        try:
            stream = client.chat.completions.create(
                model=model,
                temperature=0.2,
                stream=True,
                messages=messages,
                **extra_kwargs,
            )
            chunks: list[str] = []
            for event in stream:
                if not event.choices:
                    continue
                delta = event.choices[0].delta
                if delta and delta.content:
                    chunks.append(delta.content)
            raw_text = "".join(chunks)
            elapsed = time.monotonic() - started
            logger.info(
                "LLM %s completed in %.1fs (%d chars, attempt=%d)",
                label or model,
                elapsed,
                len(raw_text),
                idx + 1,
            )
            return _extract_json(raw_text or "{}")
        except BadRequestError as exc:
            # Provider rejected optional param (e.g. enable_thinking or response_format); try next variant
            logger.info("LLM param variant %d rejected (400), retrying simpler params: %s", idx + 1, exc)
            last_err = exc
            continue
        except Exception:
            # Do NOT multiply timeouts/network errors across variants
            raise

    assert last_err is not None
    raise last_err


def _build_client(cfg: AppConfig) -> OpenAI:
    logger.info(
        "Initializing LLM client: base_url=%r model=%r",
        cfg.env.llm_base_url,
        cfg.env.llm_model,
    )
    return OpenAI(
        api_key=cfg.env.llm_api_key,
        base_url=cfg.env.llm_base_url,
        timeout=180.0,
        max_retries=1,
    )


def _analyze_domain_with_llm(
    client: OpenAI,
    dcfg: DomainConfig,
    candidates: list[ScoredItem],
    cfg: AppConfig,
) -> list[AnalyzedItem]:
    if not candidates:
        return []

    candidate_payload = []
    for idx, sc in enumerate(candidates, start=1):
        candidate_payload.append(
            {
                "candidate_id": idx,
                "title": sc.item.title,
                "source": sc.item.source_name,
                "related_sources": sc.related_sources,
                "published_at": _format_cst(sc.item.published_at, cfg.timezone),
                "signal_tag": sc.signal_tag,
                "rule_score": sc.rule_score,
                "heat_evidence": sc.item.metrics.get("heat_evidence", ""),
                "summary": sc.item.summary[:360],
                "url": sc.item.url,
            }
        )

    min_q = cfg.filtering.min_llm_quality_score
    perspective_note = (
        f"分析视角约束：{cfg.analyst_perspective}。"
        if cfg.analyst_perspective
        else ""
    )
    system_prompt = (
        "你是一位客观、克制、重实证的科技与商业情报分析师，专注追踪 AI 与具身智能。"
        "严禁夸张、谄媚或空洞吹捧。严禁编造原文未提及的数据、融资额或指标；原文没给数字直接写“无公开硬数据”。"
        "严格执行【宁缺毋滥】原则：绝不为了凑满上限而保留低质水文、公关通稿、二手搬运或重复事件。"
        "4个正文栏位必须互不重叠、简洁直给（每栏不超过70字），禁止车轱辘话重复。"
        f"{perspective_note}"
        "你必须只输出一个合法 JSON 对象。"
    )

    user_prompt = f"""
请对【{dcfg.name}】（关注范围：{dcfg.description}）的以下 {len(candidate_payload)} 条候选情报进行严格筛选与结构化分析。

筛选规则（严格遵守）：
1. 最多保留 {dcfg.max_items} 条；宁缺毋滥，只保留 quality_score >= {min_q} 的真正高信号条目（可能只有 3~8 条，完全正常）。
2. 若多条候选实质报道同一事件，只保留信息量最高的一条，其余淘汰。
3. 兼顾“最新”与“热门”，但真实技术/商业增量价值优先。
4. 评分标准（quality_score, 1.0~10.0）：
   - 9.0~10.0：重大模型/产品/机器人发布、开源爆款、关键融资或明确商业拐点
   - 7.5~8.9：具备明确技术差异化、硬指标突破或商业落地参考价值的新进展
   - 7.0~7.4：有实质信息增量的行业动态
   - <7.0：公关软文、泛泛观点、缺乏具体事实或边缘弱相关（直接淘汰，不输出）

候选清单（JSON）：
{json.dumps(candidate_payload, ensure_ascii=False)}

请严格返回以下单个 JSON 对象（所有分析使用简洁客观的中文，4栏正文互不重复）：
{{
  "selected_items": [
    {{
      "candidate_id": 1,
      "quality_score": 8.5,
      "signal_tag": "最新|热门|最新·热门",
      "maturity_stage": "论文概念|实验室Demo|开源可用|小批量试点|规模商用",
      "action_level": "重点跟进|持续观察|仅作了解",
      "title_zh": "不超过28字的精准中文标题（去标题党）",
      "one_liner": "一句话点透核心增量价值（不超过45字，用于微信索引）",
      "core_facts": "1-2句客观事实：谁发布了什么、核心机制是什么（不写空话）",
      "key_metrics": "只列原文可核验硬数字（参数/成本/速度/融资/交付量/Star等）；原文未披露则直接写“无公开硬数据”",
      "bottleneck_and_risk": "距真实规模落地最卡脖子的1-2个工程/成本/伪需求硬伤",
      "business_opportunity": "利好上/中/下游哪个产业链环节，以及具体可切入的商业机会",
      "keywords": ["关键词1", "关键词2", "关键词3"]
    }}
  ]
}}
""".strip()

    parsed = _chat_json(
        client,
        model=cfg.env.llm_model,
        system=system_prompt,
        user=user_prompt,
        label=f"domain:{dcfg.key}",
    )

    cand_map = {idx: sc for idx, sc in enumerate(candidates, start=1)}
    results: list[AnalyzedItem] = []
    used_ids: set[int] = set()

    raw_selected = parsed.get("selected_items") or []
    # Sort by LLM quality_score descending, then rule_score descending
    raw_selected.sort(
        key=lambda r: (
            float(r.get("quality_score") or 0.0),
            cand_map[int(r["candidate_id"])].rule_score
            if str(r.get("candidate_id", "")).isdigit() and int(r["candidate_id"]) in cand_map
            else 0.0,
        ),
        reverse=True,
    )

    for entry in raw_selected:
        try:
            cid = int(entry.get("candidate_id"))
        except (TypeError, ValueError):
            continue
        if cid in used_ids or cid not in cand_map:
            continue
        q_score = round(float(entry.get("quality_score") or 0.0), 1)
        if cfg.filtering.strict_quality_mode and q_score < min_q:
            continue
        if len(results) >= dcfg.max_items:
            break

        used_ids.add(cid)
        sc = cand_map[cid]
        tag = entry.get("signal_tag")
        if tag not in ("最新", "热门", "最新·热门"):
            tag = sc.signal_tag

        code = f"{dcfg.code_prefix}{len(results) + 1}"
        results.append(
            AnalyzedItem(
                code=code,
                domain=dcfg.key,  # type: ignore[arg-type]
                domain_name=dcfg.name,
                signal_tag=tag,  # type: ignore[arg-type]
                maturity_stage=_normalize_maturity(entry.get("maturity_stage")),
                action_level=_normalize_action(entry.get("action_level"), q_score),
                title_zh=str(entry.get("title_zh") or sc.item.title).strip()[:60],
                original_title=sc.item.title,
                url=sc.item.url,
                source_name=sc.item.source_name,
                published_at=_format_cst(sc.item.published_at, cfg.timezone),
                quality_score=q_score,
                rule_score=sc.rule_score,
                heat_evidence=str(sc.item.metrics.get("heat_evidence") or sc.item.source_name),
                one_liner=str(entry.get("one_liner") or "").strip()[:120],
                core_facts=str(entry.get("core_facts") or "").strip(),
                key_metrics=str(entry.get("key_metrics") or "无公开硬数据").strip(),
                bottleneck_and_risk=str(entry.get("bottleneck_and_risk") or "").strip(),
                business_opportunity=str(entry.get("business_opportunity") or "").strip(),
                keywords=[str(k).strip() for k in (entry.get("keywords") or [])[:5] if str(k).strip()],
                fingerprint=sc.fingerprint,
                cluster_count=sc.cluster_count,
            )
        )

    return results


def _synthesize_executive_with_llm(
    client: OpenAI,
    domain_items: dict[DomainKey, list[AnalyzedItem]],
    cfg: AppConfig,
) -> tuple[str, str, list[TopPick]]:
    flat = []
    for key in DOMAIN_ORDER:
        dcfg = cfg.domains[key]
        for item in domain_items[key]:
            flat.append(
                {
                    "code": item.code,
                    "domain_short": dcfg.short_name,
                    "signal_tag": item.signal_tag,
                    "quality_score": item.quality_score,
                    "title_zh": item.title_zh,
                    "one_liner": item.one_liner,
                    "heat_evidence": item.heat_evidence,
                    "business_opportunity": item.business_opportunity,
                }
            )

    if not flat:
        return (
            "今日经严格质量阈值过滤后，两大方向均无达标高价值情报（宁缺毋滥，未强行凑数）。",
            "今日无显著跨领域趋势信号。",
            [],
        )

    top_n = min(cfg.output.top_must_reads, len(flat))
    prompt = f"""
以下是今日经筛选后的全部高价值情报条目（共 {len(flat)} 条）：
{json.dumps(flat, ensure_ascii=False)}

请基于以上事实生成简洁、客观的每日总览，严格返回单个 JSON 对象：
{{
  "executive_summary": "3句以内的今日全景客观摘要（点出最核心的行业变化，不要空话套话）",
  "cross_domain_trend": "1-2句跨领域观察（例如 AI 与具身智能之间的联动；如今日确实无明显联动，直接客观说明）",
  "top_picks": [
    {{
      "code": "条目编号，如 A1 / B2（必须严格来自输入列表）",
      "why_must_read": "不超过45字说明为何今日必看（突出商业/技术拐点）"
    }}
  ]
}}
要求：top_picks 选出最重要的 {top_n} 条，尽量兼顾不同领域但以真实价值为先。
""".strip()

    parsed = _chat_json(
        client,
        model=cfg.env.llm_model,
        system="你是严谨的科技商业情报主编，只依据输入事实总结，只输出合法 JSON。",
        user=prompt,
        label="executive_synthesis",
    )

    # Unwrap accidental single nested container (e.g. {"summary": {"executive_summary": ...}})
    if "executive_summary" not in parsed and "top_picks" not in parsed:
        for val in parsed.values():
            if isinstance(val, dict) and ("executive_summary" in val or "top_picks" in val):
                parsed = val
                break

    item_map = {x["code"]: x for x in flat}
    picks: list[TopPick] = []
    for p in parsed.get("top_picks") or []:
        if not isinstance(p, dict):
            continue
        code = str(p.get("code") or "").strip().upper()
        if code not in item_map or any(ep.code == code for ep in picks):
            continue
        meta = item_map[code]
        picks.append(
            TopPick(
                code=code,
                domain_short=meta["domain_short"],
                title_zh=meta["title_zh"],
                why_must_read=str(p.get("why_must_read") or meta["one_liner"]).strip()[:100],
            )
        )
        if len(picks) >= top_n:
            break

    exec_summary = str(parsed.get("executive_summary") or "").strip()
    trend = str(parsed.get("cross_domain_trend") or "").strip()

    # Deterministic safety net: never ship a blank executive summary or empty Top 3 when items exist
    if not exec_summary or not picks:
        logger.warning(
            "Executive synthesis incomplete (keys=%s), backfilling missing fields deterministically",
            list(parsed.keys()),
        )
        ranked_items = sorted(
            [item for key in DOMAIN_ORDER for item in domain_items[key]],
            key=lambda x: (x.action_level == "重点跟进", x.quality_score, x.rule_score),
            reverse=True,
        )
        if not picks:
            picks = [
                TopPick(
                    code=it.code,
                    domain_short=cfg.domains[it.domain].short_name,
                    title_zh=it.title_zh,
                    why_must_read=(it.one_liner or it.core_facts)[:90],
                )
                for it in ranked_items[:top_n]
            ]
        if not exec_summary:
            highlights = "；".join(f"[{p.code}] {p.title_zh}" for p in picks[:3])
            exec_summary = (
                f"今日经宁缺毋滥筛选共入选 {len(flat)} 条高信号情报"
                f"（AI {len(domain_items['ai'])} 条 / 具身智能 {len(domain_items['embodied'])} 条）。"
                f"核心焦点：{highlights}。"
            )
        if not trend:
            trend = "跨领域联动信号较弱，两大方向以各自核心技术与商业落地进展为主。"

    return exec_summary, trend, picks


def _heuristic_fallback_domain(
    dcfg: DomainConfig,
    candidates: list[ScoredItem],
    cfg: AppConfig,
) -> list[AnalyzedItem]:
    """Deterministic fallback when no LLM_API_KEY is configured (dry-run / pipeline testing)."""
    results: list[AnalyzedItem] = []
    # Map rule_score (0..100) conservatively to a 1..10 score; keep only strong rule signals
    for sc in candidates:
        est_quality = round(min(9.5, max(5.0, 4.5 + sc.rule_score * 0.06)), 1)
        if cfg.filtering.strict_quality_mode and est_quality < cfg.filtering.min_llm_quality_score:
            continue
        if len(results) >= dcfg.max_items:
            break
        code = f"{dcfg.code_prefix}{len(results) + 1}"
        snippet = sc.item.summary[:160] if sc.item.summary else "原文未提供摘要，请点击原文查看详情。"
        fallback_maturity: MaturityStage = (
            "论文概念"
            if sc.item.source_type in ("arxiv", "huggingface")
            else ("开源可用" if sc.item.source_type == "github" else "实验室Demo")
        )
        fallback_action: ActionLevel = "重点跟进" if est_quality >= 8.5 else "持续观察"
        results.append(
            AnalyzedItem(
                code=code,
                domain=dcfg.key,  # type: ignore[arg-type]
                domain_name=dcfg.name,
                signal_tag=sc.signal_tag,
                maturity_stage=fallback_maturity,
                action_level=fallback_action,
                title_zh=sc.item.title[:60],
                original_title=sc.item.title,
                url=sc.item.url,
                source_name=sc.item.source_name,
                published_at=_format_cst(sc.item.published_at, cfg.timezone),
                quality_score=est_quality,
                rule_score=sc.rule_score,
                heat_evidence=str(sc.item.metrics.get("heat_evidence") or sc.item.source_name),
                one_liner=snippet[:70],
                core_facts=snippet,
                key_metrics=str(sc.item.metrics.get("heat_evidence") or "无公开硬数据"),
                bottleneck_and_risk="[未配置 LLM_API_KEY，当前为规则初筛模式；配置后自动输出落地瓶颈与风险]",
                business_opportunity="[未配置 LLM_API_KEY，当前为规则初筛模式；配置后自动输出商业机会与产业链环节]",
                keywords=sc.matched_keywords[:4],
                fingerprint=sc.fingerprint,
                cluster_count=sc.cluster_count,
            )
        )
    return results


def build_daily_report(
    candidates_by_domain: dict[DomainKey, list[ScoredItem]],
    stats: PipelineStats,
    cfg: AppConfig,
    *,
    report_date: str,
    use_llm: bool = True,
) -> DailyReport:
    generated_at = now_in_tz(cfg.timezone).strftime("%Y-%m-%d %H:%M:%S %Z")
    domain_items: dict[DomainKey, list[AnalyzedItem]] = {k: [] for k in DOMAIN_ORDER}

    can_use_llm = use_llm and bool(cfg.env.llm_api_key)
    if can_use_llm:
        client = _build_client(cfg)
        stats.analysis_mode = "llm"
        for key in DOMAIN_ORDER:
            dcfg = cfg.domains[key]
            try:
                domain_items[key] = _analyze_domain_with_llm(
                    client, dcfg, candidates_by_domain[key], cfg
                )
            except Exception as exc:
                logger.exception("LLM analysis failed for domain %s, falling back to heuristic", key)
                domain_items[key] = _heuristic_fallback_domain(dcfg, candidates_by_domain[key], cfg)
                stats.analysis_mode = "heuristic_fallback"
                logger.warning("Fallback error detail: %s", exc)

        try:
            exec_summary, trend, top_picks = _synthesize_executive_with_llm(
                client, domain_items, cfg
            )
        except Exception as exc:
            logger.warning("Executive synthesis failed, using deterministic summary: %s", exc)
            exec_summary, trend, top_picks = _build_fallback_synthesis(domain_items, cfg)
    else:
        stats.analysis_mode = "heuristic_fallback"
        for key in DOMAIN_ORDER:
            dcfg = cfg.domains[key]
            domain_items[key] = _heuristic_fallback_domain(dcfg, candidates_by_domain[key], cfg)
        exec_summary, trend, top_picks = _build_fallback_synthesis(domain_items, cfg)

    stats.per_domain_selected = {k: len(domain_items[k]) for k in DOMAIN_ORDER}
    stats.per_domain_max = {k: cfg.domains[k].max_items for k in DOMAIN_ORDER}
    stats.final_selected = sum(stats.per_domain_selected.values())

    report_url = (
        f"{cfg.env.report_base_url}/reports/{report_date}.html"
        if cfg.env.report_base_url
        else ""
    )

    return DailyReport(
        report_date=report_date,
        generated_at=generated_at,
        executive_summary=exec_summary,
        cross_domain_trend=trend,
        top_picks=top_picks,
        domains=domain_items,
        stats=stats,
        report_url=report_url,
    )


def _build_fallback_synthesis(
    domain_items: dict[DomainKey, list[AnalyzedItem]], cfg: AppConfig
) -> tuple[str, str, list[TopPick]]:
    all_items = [
        item
        for key in DOMAIN_ORDER
        for item in domain_items[key]
    ]
    all_items.sort(key=lambda x: (x.quality_score, x.rule_score), reverse=True)

    counts = (
        f"AI {len(domain_items['ai'])} 条 / "
        f"具身智能 {len(domain_items['embodied'])} 条"
    )
    exec_summary = (
        f"当前处于无 LLM API Key 的规则试运行模式，已按冷热量化规则初筛出 {len(all_items)} 条高信号条目（{counts}）。"
        "在 .env 填入 LLM_API_KEY 后将自动解锁深度中文编译与商业机会拆解。"
    )
    trend = "需配置 LLM_API_KEY 后生成跨领域趋势洞察。"
    top_picks = [
        TopPick(
            code=item.code,
            domain_short=cfg.domains[item.domain].short_name,
            title_zh=item.title_zh,
            why_must_read=f"[{item.signal_tag}] {item.heat_evidence}",
        )
        for item in all_items[: cfg.output.top_must_reads]
    ]
    return exec_summary, trend, top_picks


def deep_dive_item_with_llm(
    item: AnalyzedItem,
    user_request: str,
    cfg: AppConfig,
) -> str:
    """On-demand deep dive for interactive commands (CLI now, WeCom Phase A later)."""
    if not cfg.env.llm_api_key:
        return "当前未配置 LLM_API_KEY，无法执行实时深挖。请先在 .env 中配置后重试。"

    client = _build_client(cfg)
    prompt = f"""
用户针对编号 [{item.code}] 的情报提出了进一步请求：{user_request}

该情报已记录的事实与分析如下：
- 标题：{item.title_zh}（原题：{item.original_title}）
- 来源：{item.source_name} | 发布时间：{item.published_at} | 热度证据：{item.heat_evidence}
- 原文链接：{item.url}
- 成熟度：{item.maturity_stage} | 跟进级别：{item.action_level}
- 核心事实：{item.core_facts}
- 关键数据与硬指标：{item.key_metrics}
- 落地瓶颈与风险：{item.bottleneck_and_risk}
- 商业机会与产业链环节：{item.business_opportunity}

请客观、具体、不吹捧地回应用户的请求（控制在 350~600 字以内，便于手机微信阅读；不编造未披露数据）。
""".strip()

    resp = client.chat.completions.create(
        model=cfg.env.llm_model,
        temperature=0.3,
        messages=[
            {
                "role": "system",
                "content": "你是严谨的科技商业分析师与内容策展人，回答精炼、结构清晰、无废话。",
            },
            {"role": "user", "content": prompt},
        ],
    )
    return (resp.choices[0].message.content or "").strip()
