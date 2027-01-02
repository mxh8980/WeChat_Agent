from __future__ import annotations

import httpx

from intel_agent.channels.base import NotificationChannel, PushResult


class ServerChanChannel(NotificationChannel):
    """Server酱 Turbo WeChat push channel."""

    name = "serverchan"

    def __init__(self, sendkey: str, verify_ssl: bool = True) -> None:
        self.sendkey = sendkey
        self.verify_ssl = verify_ssl

    def send(
        self,
        *,
        title: str,
        markdown_body: str,
        html_body: str,
        report_url: str = "",
        extra: dict[str, str] | None = None,
    ) -> PushResult:
        if not self.sendkey:
            return PushResult(
                channel=self.name,
                success=False,
                detail="缺少 SERVERCHAN_SENDKEY 配置。",
            )
        url = f"https://sctapi.ftqq.com/{self.sendkey}.send"
        resp = httpx.post(
            url,
            data={"title": title[:100], "desp": markdown_body},
            timeout=20.0,
            verify=self.verify_ssl,
        )
        resp.raise_for_status()
        data = resp.json()
        ok = data.get("code") == 0
        return PushResult(
            channel=self.name,
            success=ok,
            detail=str(data.get("message") or data),
        )
