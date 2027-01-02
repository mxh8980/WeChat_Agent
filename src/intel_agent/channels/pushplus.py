from __future__ import annotations

import httpx

from intel_agent.channels.base import NotificationChannel, PushResult


class PushPlusChannel(NotificationChannel):
    """PushPlus WeChat push channel (scan QR to bind WeChat)."""

    name = "pushplus"
    endpoint = "https://www.pushplus.plus/send"

    def __init__(self, token: str, topic: str = "", verify_ssl: bool = True) -> None:
        self.token = token
        self.topic = topic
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
        if not self.token:
            return PushResult(
                channel=self.name,
                success=False,
                detail="缺少 PUSHPLUS_TOKEN 配置。",
            )
        payload = {
            "token": self.token,
            "title": title[:100],
            "content": html_body or markdown_body,
            "template": "html" if html_body else "markdown",
        }
        if self.topic:
            payload["topic"] = self.topic

        resp = httpx.post(self.endpoint, json=payload, timeout=20.0, verify=self.verify_ssl)
        resp.raise_for_status()
        data = resp.json()
        ok = data.get("code") == 200
        return PushResult(
            channel=self.name,
            success=ok,
            detail=str(data.get("msg") or data),
        )
