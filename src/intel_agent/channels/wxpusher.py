from __future__ import annotations

import httpx

from intel_agent.channels.base import NotificationChannel, PushResult


class WxPusherChannel(NotificationChannel):
    """WxPusher (free WeChat official service account push, supports HTML + report URL)."""

    name = "wxpusher"
    endpoint = "https://wxpusher.zjiecode.com/api/send/message"

    def __init__(self, app_token: str, uids: list[str], verify_ssl: bool = True) -> None:
        self.app_token = app_token
        self.uids = uids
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
        if not self.app_token or not self.uids:
            return PushResult(
                channel=self.name,
                success=False,
                detail="缺少 WXPUSHER_APP_TOKEN 或 WXPUSHER_UIDS 配置。",
            )
        payload = {
            "appToken": self.app_token,
            "content": html_body or markdown_body,
            "summary": title[:95],
            "contentType": 2 if html_body else 3,  # 2=HTML, 3=Markdown
            "uids": self.uids,
            "verifyPay": False,
        }
        if report_url:
            payload["url"] = report_url

        resp = httpx.post(self.endpoint, json=payload, timeout=20.0, verify=self.verify_ssl)
        resp.raise_for_status()
        data = resp.json()
        ok = bool(data.get("success")) and data.get("code") == 1000
        return PushResult(
            channel=self.name,
            success=ok,
            detail=str(data.get("msg") or data),
        )
