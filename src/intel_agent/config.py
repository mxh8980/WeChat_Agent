from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


def _clean_env(name: str, default: str = "") -> str:
    raw = os.getenv(name)
    if raw is None:
        return default
    # Remove invisible Unicode format/control characters (e.g. ZWSP/BOM from web copy-paste)
    no_ctrl = "".join(ch for ch in raw if unicodedata.category(ch) not in {"Cf", "Cc"})
    cleaned = no_ctrl.strip().strip("\"'`").strip()
    return cleaned if cleaned else default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class DomainConfig:
    key: str
    code_prefix: str
    name: str
    short_name: str
    description: str
    max_items: int
    target_latest_ratio: float
    strong_keywords: list[str]
    normal_keywords: list[str]


@dataclass
class FilteringConfig:
    strict_quality_mode: bool = True
    latest_window_hours: int = 48
    hot_window_hours: int = 168
    dedup_memory_days: int = 7
    min_rule_score: float = 26.0
    llm_candidate_pool_per_domain: int = 18
    min_llm_quality_score: float = 7.0
    title_similarity_threshold: float = 0.72


@dataclass
class OutputConfig:
    db_path: Path
    snapshots_dir: Path
    markdown_dir: Path
    html_dir: Path
    site_root: Path
    top_must_reads: int = 3


@dataclass
class EnvConfig:
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_triage_model: str = ""
    push_channel: str = "wx_test"
    wx_test_app_id: str = ""
    wx_test_app_secret: str = ""
    wx_test_template_id: str = ""
    wx_test_openids: list[str] = field(default_factory=list)
    wxpusher_app_token: str = ""
    wxpusher_uids: list[str] = field(default_factory=list)
    pushplus_token: str = ""
    pushplus_topic: str = ""
    serverchan_sendkey: str = ""
    wecom_corp_id: str = ""
    wecom_agent_id: str = ""
    wecom_secret: str = ""
    wecom_to_user: str = "@all"
    report_base_url: str = ""
    github_token: str = ""
    http_proxy: str = ""
    http_verify_ssl: bool = True


@dataclass
class AppConfig:
    project_root: Path
    timezone: str
    analyst_perspective: str
    domains: dict[str, DomainConfig]
    filtering: FilteringConfig
    noise_keywords: list[str]
    output: OutputConfig
    sources: dict[str, Any]
    env: EnvConfig


def find_project_root(start: Path | None = None) -> Path:
    candidates = [start] if start else [Path.cwd(), Path(__file__).resolve().parents[2]]
    for base in candidates:
        cur = base.resolve()
        for parent in (cur, *cur.parents):
            if (parent / "config" / "settings.yaml").exists():
                return parent
    return Path.cwd().resolve()


def load_config(project_root: Path | None = None) -> AppConfig:
    root = find_project_root(project_root)
    load_dotenv(root / ".env", override=False)

    with open(root / "config" / "settings.yaml", "r", encoding="utf-8") as f:
        settings_raw = yaml.safe_load(f) or {}

    with open(root / "config" / "sources.yaml", "r", encoding="utf-8") as f:
        sources_raw = yaml.safe_load(f) or {}

    domains: dict[str, DomainConfig] = {}
    for key, cfg in settings_raw.get("domains", {}).items():
        kw = cfg.get("keywords", {})
        domains[key] = DomainConfig(
            key=key,
            code_prefix=cfg["code_prefix"],
            name=cfg["name"],
            short_name=cfg["short_name"],
            description=cfg.get("description", ""),
            max_items=int(cfg.get("max_items", 10)),
            target_latest_ratio=float(cfg.get("target_latest_ratio", 0.5)),
            strong_keywords=[k.lower() for k in kw.get("strong", [])],
            normal_keywords=[k.lower() for k in kw.get("normal", [])],
        )

    f_raw = settings_raw.get("filtering", {})
    filtering = FilteringConfig(
        strict_quality_mode=bool(f_raw.get("strict_quality_mode", True)),
        latest_window_hours=int(f_raw.get("latest_window_hours", 48)),
        hot_window_hours=int(f_raw.get("hot_window_hours", 168)),
        dedup_memory_days=int(f_raw.get("dedup_memory_days", 7)),
        min_rule_score=float(f_raw.get("min_rule_score", 26.0)),
        llm_candidate_pool_per_domain=int(f_raw.get("llm_candidate_pool_per_domain", 18)),
        min_llm_quality_score=float(f_raw.get("min_llm_quality_score", 7.0)),
        title_similarity_threshold=float(f_raw.get("title_similarity_threshold", 0.72)),
    )

    out_raw = settings_raw.get("output", {})
    output = OutputConfig(
        db_path=root / out_raw.get("db_path", "data/intel.db"),
        snapshots_dir=root / out_raw.get("snapshots_dir", "data/snapshots"),
        markdown_dir=root / out_raw.get("markdown_dir", "reports"),
        html_dir=root / out_raw.get("html_dir", "docs/reports"),
        site_root=root / out_raw.get("site_root", "docs"),
        top_must_reads=int(out_raw.get("top_must_reads", 3)),
    )

    uids_raw = _clean_env("WXPUSHER_UIDS")
    uids = [u.strip() for u in uids_raw.split(",") if u.strip()]
    openids_raw = _clean_env("WX_TEST_OPENIDS")
    wx_test_openids = [u.strip() for u in openids_raw.split(",") if u.strip()]

    llm_base_url = _clean_env("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    if llm_base_url and not llm_base_url.startswith(("http://", "https://")):
        llm_base_url = "https://" + llm_base_url.lstrip("/")

    env = EnvConfig(
        llm_api_key=_clean_env("LLM_API_KEY"),
        llm_base_url=llm_base_url,
        llm_model=_clean_env("LLM_MODEL", "deepseek-chat"),
        llm_triage_model=_clean_env("LLM_TRIAGE_MODEL"),
        push_channel=_clean_env("PUSH_CHANNEL", "wx_test").lower(),
        wx_test_app_id=_clean_env("WX_TEST_APP_ID"),
        wx_test_app_secret=_clean_env("WX_TEST_APP_SECRET"),
        wx_test_template_id=_clean_env("WX_TEST_TEMPLATE_ID"),
        wx_test_openids=wx_test_openids,
        wxpusher_app_token=_clean_env("WXPUSHER_APP_TOKEN"),
        wxpusher_uids=uids,
        pushplus_token=_clean_env("PUSHPLUS_TOKEN"),
        pushplus_topic=_clean_env("PUSHPLUS_TOPIC"),
        serverchan_sendkey=_clean_env("SERVERCHAN_SENDKEY"),
        wecom_corp_id=_clean_env("WECOM_CORP_ID"),
        wecom_agent_id=_clean_env("WECOM_AGENT_ID"),
        wecom_secret=_clean_env("WECOM_SECRET"),
        wecom_to_user=_clean_env("WECOM_TO_USER", "@all"),
        report_base_url=_clean_env("REPORT_BASE_URL").rstrip("/"),
        github_token=_clean_env("GITHUB_TOKEN"),
        http_proxy=_clean_env("HTTP_PROXY"),
        http_verify_ssl=_env_bool("HTTP_VERIFY_SSL", True),
    )

    return AppConfig(
        project_root=root,
        timezone=settings_raw.get("timezone", "Asia/Shanghai"),
        analyst_perspective=str(settings_raw.get("analyst_perspective", "") or "").strip(),
        domains=domains,
        filtering=filtering,
        noise_keywords=[k.lower() for k in settings_raw.get("noise_keywords", [])],
        output=output,
        sources=sources_raw,
        env=env,
    )
