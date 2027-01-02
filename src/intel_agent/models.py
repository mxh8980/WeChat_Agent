from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

DomainKey = Literal["ai", "embodied"]
DOMAIN_ORDER: tuple[DomainKey, ...] = ("ai", "embodied")
SignalTag = Literal["最新", "热门", "最新·热门"]
MaturityStage = Literal["论文概念", "实验室Demo", "开源可用", "小批量试点", "规模商用"]
ActionLevel = Literal["重点跟进", "持续观察", "仅作了解"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RawItem(BaseModel):
    source_name: str
    source_type: Literal["rss", "hackernews", "huggingface", "arxiv", "github"]
    title: str
    url: str
    canonical_url: str = ""
    summary: str = ""
    published_at: datetime | None = None
    collected_at: datetime = Field(default_factory=utc_now)
    lang: str = "en"
    domain_hint: str = "auto"
    source_weight: float = 1.0
    require_keyword_match: bool = False
    is_hot_feed: bool = False
    metrics: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)


class ScoredItem(BaseModel):
    item: RawItem
    domain: DomainKey
    domain_confidence: float = 0.0
    freshness_score: float = 0.0
    heat_score: float = 0.0
    authority_score: float = 0.0
    rule_score: float = 0.0
    signal_tag: SignalTag = "最新"
    cluster_count: int = 1
    related_sources: list[str] = Field(default_factory=list)
    fingerprint: str = ""
    matched_keywords: list[str] = Field(default_factory=list)


class AnalyzedItem(BaseModel):
    code: str
    domain: DomainKey
    domain_name: str
    signal_tag: SignalTag
    maturity_stage: MaturityStage = "开源可用"
    action_level: ActionLevel = "持续观察"
    title_zh: str
    original_title: str
    url: str
    source_name: str
    published_at: str
    quality_score: float
    rule_score: float
    heat_evidence: str
    one_liner: str
    core_facts: str
    key_metrics: str = "无公开硬数据"
    bottleneck_and_risk: str = ""
    business_opportunity: str = ""
    keywords: list[str] = Field(default_factory=list)
    fingerprint: str = ""
    cluster_count: int = 1


class TopPick(BaseModel):
    code: str
    domain_short: str
    title_zh: str
    why_must_read: str


class PipelineStats(BaseModel):
    total_collected: int = 0
    after_dedup: int = 0
    after_domain_filter: int = 0
    candidates_sent_to_llm: int = 0
    final_selected: int = 0
    per_domain_candidates: dict[str, int] = Field(default_factory=dict)
    per_domain_selected: dict[str, int] = Field(default_factory=dict)
    per_domain_max: dict[str, int] = Field(default_factory=dict)
    source_stats: dict[str, dict[str, Any]] = Field(default_factory=dict)
    analysis_mode: Literal["llm", "heuristic_fallback"] = "llm"


class DailyReport(BaseModel):
    report_date: str
    generated_at: str
    executive_summary: str
    cross_domain_trend: str
    top_picks: list[TopPick] = Field(default_factory=list)
    domains: dict[DomainKey, list[AnalyzedItem]] = Field(
        default_factory=lambda: {"ai": [], "embodied": []}
    )
    stats: PipelineStats = Field(default_factory=PipelineStats)
    report_url: str = ""

    def all_items(self) -> list[AnalyzedItem]:
        ordered: list[AnalyzedItem] = []
        for key in DOMAIN_ORDER:
            ordered.extend(self.domains.get(key, []))
        return ordered

    def find_by_code(self, code: str) -> AnalyzedItem | None:
        target = code.strip().upper()
        for item in self.all_items():
            if item.code.upper() == target:
                return item
        return None
