from __future__ import annotations

import argparse
import logging
import sys

from intel_agent.channels import create_channel
from intel_agent.collectors import collect_all
from intel_agent.config import load_config
from intel_agent.interactive import handle_command
from intel_agent.runner import run_daily_pipeline
from intel_agent.storage import IntelDB


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # Prevent httpx from printing full request URLs (which may include query access_token)
    if not verbose:
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpx2").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
        logging.getLogger("httpcore2").setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="intel-agent",
        description="AI / 具身智能 每日情报自动化 Agent",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    sub = parser.add_subparsers(dest="command", required=True)

    # run
    p_run = sub.add_parser("run", help="执行完整每日情报采集、分析、生成报告与推送")
    p_run.add_argument("--date", default=None, help="指定报告日期 YYYY-MM-DD（默认今日）")
    p_run.add_argument("--dry-run", action="store_true", help="试运行：仅输出控制台预览，不发微信、不写推送去重记忆")
    p_run.add_argument("--no-llm", action="store_true", help="跳过大模型，仅用规则冷热打分试跑")
    p_run.add_argument("--channel", default=None, help="临时覆盖推送通道: wxpusher|pushplus|serverchan|wecom|console")
    p_run.add_argument("--ignore-memory", action="store_true", help="忽略 7 天已推送记忆（重跑调试用）")

    # query
    p_query = sub.add_parser("query", help="按编号查询或深挖条目（如：看 B1 / 深挖 A2 / 帮助）")
    p_query.add_argument("text", help="查询指令，例如 '看 B1' 或 '今日汇总'")
    p_query.add_argument("--date", default=None, help="指定查询日期 YYYY-MM-DD（默认最新一期）")

    # sources
    sub.add_parser("sources", help="探测所有已配置的免费公开数据源健康度")

    # test-push
    p_push = sub.add_parser("test-push", help="发送一条测试消息验证微信推送通道")
    p_push.add_argument("--channel", default=None, help="临时指定推送通道")

    args = parser.parse_args(argv)
    _configure_logging(args.verbose)
    cfg = load_config()

    if args.command == "run":
        outcome = run_daily_pipeline(
            cfg,
            report_date=args.date,
            use_llm=not args.no_llm,
            dry_run=args.dry_run,
            push_channel_override=args.channel,
            skip_dedup_memory=args.ignore_memory,
        )
        print("\n=== 运行完成 ===")
        print(f"报告日期  : {outcome.report.report_date}")
        print(f"分析模式  : {outcome.report.stats.analysis_mode}")
        print(
            f"精选数量  : {outcome.report.stats.final_selected} "
            f"(AI {outcome.report.stats.per_domain_selected.get('ai', 0)} / "
            f"具身智能 {outcome.report.stats.per_domain_selected.get('embodied', 0)})"
        )
        print(f"HTML 报告 : {outcome.files['html']}")
        print(f"MD 报告   : {outcome.files['markdown']}")
        if outcome.push_result:
            print(
                f"推送结果  : [{outcome.push_result.channel}] "
                f"{'成功' if outcome.push_result.success else '失败'} - {outcome.push_result.detail}"
            )
            return 0 if outcome.push_result.success else 1
        return 0

    if args.command == "query":
        db = IntelDB(cfg.output.db_path)
        reply = handle_command(args.text, db, cfg, report_date=args.date)
        print(reply)
        return 0

    if args.command == "sources":
        items, stats = collect_all(cfg)
        ok_cnt = sum(1 for v in stats.values() if v["status"] == "ok")
        print(f"\n共测试 {len(stats)} 个数据源：成功 {ok_cnt} 个，累计抓取 {len(items)} 条原始条目\n")
        for name, st in stats.items():
            mark = "OK  " if st["status"] == "ok" else "FAIL"
            extra = st.get("error", "")
            print(f"[{mark}] {name:28s} count={st['count']:3d}  {extra}")
        return 0

    if args.command == "test-push":
        channel = create_channel(cfg, override=args.channel)
        res = channel.send(
            title="情报 Agent 推送通道测试",
            markdown_body="这是一条测试消息。若你在微信中看到此内容，说明方案 B 推送通道已打通。",
            html_body="<p>这是一条测试消息。若你在微信中看到此内容，说明 <strong>方案 B 推送通道已打通</strong>。</p>",
            report_url=cfg.env.report_base_url,
        )
        print(f"[{res.channel}] {'成功' if res.success else '失败'}: {res.detail}")
        return 0 if res.success else 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
