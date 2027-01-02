from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from intel_agent.collectors.base import canonicalize_url
from intel_agent.models import AnalyzedItem, DailyReport


class IntelDB:
    """SQLite persistence for cross-day deduplication and Phase A interactive item lookup."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS seen_items (
                    fingerprint TEXT PRIMARY KEY,
                    canonical_url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    last_pushed_date TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_seen_url ON seen_items(canonical_url);
                CREATE INDEX IF NOT EXISTS idx_seen_pushed ON seen_items(last_pushed_date);

                CREATE TABLE IF NOT EXISTS daily_reports (
                    report_date TEXT PRIMARY KEY,
                    generated_at TEXT NOT NULL,
                    executive_summary TEXT NOT NULL,
                    cross_domain_trend TEXT NOT NULL,
                    report_url TEXT NOT NULL DEFAULT '',
                    report_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS daily_items (
                    report_date TEXT NOT NULL,
                    code TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    title_zh TEXT NOT NULL,
                    url TEXT NOT NULL,
                    quality_score REAL NOT NULL,
                    item_json TEXT NOT NULL,
                    PRIMARY KEY (report_date, code)
                );

                CREATE INDEX IF NOT EXISTS idx_daily_items_date ON daily_items(report_date);
                """
            )

    def get_recently_pushed(self, memory_days: int = 7) -> tuple[set[str], set[str], list[str]]:
        """Return (fingerprints, canonical_urls, titles) pushed in the last N days."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=memory_days)).strftime("%Y-%m-%d")
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT fingerprint, canonical_url, title
                FROM seen_items
                WHERE last_pushed_date IS NOT NULL AND last_pushed_date >= ?
                """,
                (cutoff,),
            ).fetchall()
        fps = {r["fingerprint"] for r in rows}
        urls = {r["canonical_url"] for r in rows}
        titles = [r["title"] for r in rows]
        return fps, urls, titles

    def save_report(self, report: DailyReport, mark_pushed: bool = True) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO daily_reports (
                    report_date, generated_at, executive_summary,
                    cross_domain_trend, report_url, report_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(report_date) DO UPDATE SET
                    generated_at = excluded.generated_at,
                    executive_summary = excluded.executive_summary,
                    cross_domain_trend = excluded.cross_domain_trend,
                    report_url = excluded.report_url,
                    report_json = excluded.report_json
                """,
                (
                    report.report_date,
                    report.generated_at,
                    report.executive_summary,
                    report.cross_domain_trend,
                    report.report_url,
                    report.model_dump_json(),
                ),
            )

            conn.execute("DELETE FROM daily_items WHERE report_date = ?", (report.report_date,))
            for item in report.all_items():
                conn.execute(
                    """
                    INSERT INTO daily_items (
                        report_date, code, domain, title_zh, url, quality_score, item_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report.report_date,
                        item.code.upper(),
                        item.domain,
                        item.title_zh,
                        item.url,
                        item.quality_score,
                        item.model_dump_json(),
                    ),
                )
                if mark_pushed and item.fingerprint:
                    conn.execute(
                        """
                        INSERT INTO seen_items (
                            fingerprint, canonical_url, title, domain, first_seen_at, last_pushed_date
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(fingerprint) DO UPDATE SET
                            last_pushed_date = excluded.last_pushed_date
                        """,
                        (
                            item.fingerprint,
                            canonicalize_url(item.url),
                            item.original_title or item.title_zh,
                            item.domain,
                            now_iso,
                            report.report_date,
                        ),
                    )

    def get_latest_report_date(self) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT report_date FROM daily_reports ORDER BY report_date DESC LIMIT 1"
            ).fetchone()
        return row["report_date"] if row else None

    def get_report(self, report_date: str | None = None) -> DailyReport | None:
        target = report_date or self.get_latest_report_date()
        if not target:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT report_json FROM daily_reports WHERE report_date = ?",
                (target,),
            ).fetchone()
        if not row:
            return None
        return DailyReport.model_validate_json(row["report_json"])

    def get_item_by_code(self, code: str, report_date: str | None = None) -> tuple[str | None, AnalyzedItem | None]:
        target = report_date or self.get_latest_report_date()
        if not target:
            return None, None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT item_json FROM daily_items WHERE report_date = ? AND code = ?",
                (target, code.strip().upper()),
            ).fetchone()
        if not row:
            return target, None
        return target, AnalyzedItem.model_validate_json(row["item_json"])

    def list_report_summaries(self, limit: int = 30) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT report_date, generated_at, executive_summary, report_json
                FROM daily_reports
                ORDER BY report_date DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        results = []
        for r in rows:
            data = json.loads(r["report_json"])
            stats = data.get("stats", {})
            results.append(
                {
                    "report_date": r["report_date"],
                    "generated_at": r["generated_at"],
                    "executive_summary": r["executive_summary"],
                    "final_selected": stats.get("final_selected", 0),
                    "per_domain_selected": stats.get("per_domain_selected", {}),
                }
            )
        return results
