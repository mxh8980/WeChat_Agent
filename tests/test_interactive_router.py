from __future__ import annotations

from pathlib import Path

from intel_agent.config import load_config
from intel_agent.interactive import handle_command
from intel_agent.models import AnalyzedItem, DailyReport, PipelineStats
from intel_agent.storage import IntelDB


def test_interactive_query_router_and_db_lookup(tmp_path: Path):
    cfg = load_config()
    db = IntelDB(tmp_path / "intel.db")

    item_b1 = AnalyzedItem(
        code="B1",
        domain="embodied",
        domain_name="具身智能与机器人",
        signal_tag="最新·热门",
        maturity_stage="小批量试点",
        action_level="重点跟进",
        title_zh="消费级人形机器人达成 5000 台量产交付",
        original_title="Humanoid Robot Reaches 5000 Mass Production Units",
        url="https://example.com/humanoid-5000",
        source_name="量子位",
        published_at="2026-12-30 10:00",
        quality_score=8.6,
        rule_score=81.0,
        heat_evidence="2 个信源交叉报道 · 5h 内发布",
        one_liner="验证消费级人形机器人供应链量产可行性。",
        core_facts="工厂正式开放并完成首批 5000 台交付。",
        key_metrics="首批交付 5000 台，其余单价与毛利原文未披露。",
        bottleneck_and_risk="消费场景刚需度与售后故障率仍待长期检验。",
        business_opportunity="利好上游关节模组、传感器与下游场景二次开发配套服务。",
        keywords=["具身智能", "人形机器人", "量产"],
        fingerprint="fp_b1",
    )

    report = DailyReport(
        report_date="2026-12-30",
        generated_at="2026-12-30 08:30:00 CST",
        executive_summary="今日具身智能量产进展加速。",
        cross_domain_trend="大模型与机器人硬件供应链同步成熟。",
        domains={"ai": [], "embodied": [item_b1]},
        stats=PipelineStats(
            total_collected=50,
            after_dedup=30,
            final_selected=1,
            per_domain_selected={"ai": 0, "embodied": 1},
            per_domain_max={"ai": 10, "embodied": 10},
        ),
    )
    db.save_report(report, mark_pushed=True)

    # 1. Exact item lookup ("看 B1")
    reply = handle_command("看 B1", db, cfg)
    assert "消费级人形机器人达成 5000 台量产交付" in reply
    assert "小批量试点" in reply
    assert "重点跟进" in reply
    assert "关键数据与硬指标" in reply
    assert "落地瓶颈与风险" in reply
    assert "商业机会与产业链环节" in reply
    assert "竞品信号" not in reply
    assert "素材角度" not in reply
    assert "https://example.com/humanoid-5000" in reply

    # 2. Missing item code
    missing = handle_command("看 B9", db, cfg)
    assert "未找到编号 B9" in missing

    # 3. Summary command
    summary = handle_command("今日汇总", db, cfg)
    assert "每日情报简报 | 2026-12-30" in summary
    assert "B1" in summary

    # 4. Dedup memory recorded
    fps, urls, _ = db.get_recently_pushed(memory_days=7)
    assert "fp_b1" in fps
    assert "https://example.com/humanoid-5000" in urls
