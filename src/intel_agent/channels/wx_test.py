from __future__ import annotations

from typing import Any

import httpx

from intel_agent.channels.base import NotificationChannel, PushResult


def _trim(text: str, max_len: int) -> str:
    cleaned = (text or "").strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


class WeChatTestAccountChannel(NotificationChannel):
    """
    WeChat Official Sandbox Test Account (微信公众平台接口测试号) template message channel.
    100% free, official WeChat API, no enterprise license, no IP whitelist required,
    delivers clickable cards directly into personal WeChat.
    """

    name = "wx_test"
    token_url = "https://api.weixin.qq.com/cgi-bin/token"
    send_url = "https://api.weixin.qq.com/cgi-bin/message/template/send"

    def __init__(
        self,
        app_id: str,
        app_secret: str,
        template_id: str,
        openids: list[str],
        verify_ssl: bool = True,
    ) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.template_id = template_id
        self.openids = openids
        self.verify_ssl = verify_ssl

    def _get_access_token(self) -> str:
        resp = httpx.get(
            self.token_url,
            params={
                "grant_type": "client_credential",
                "appid": self.app_id,
                "secret": self.app_secret,
            },
            timeout=15.0,
            verify=self.verify_ssl,
        )
        resp.raise_for_status()
        data = resp.json()
        if not data.get("access_token"):
            raise RuntimeError(f"获取微信 access_token 失败: {data}")
        return str(data["access_token"])

    def _build_template_data(
        self,
        *,
        title: str,
        markdown_body: str,
        extra: dict[str, str] | None,
    ) -> dict[str, dict[str, str]]:
        ex = extra or {}
        stats_text = _trim(ex.get("stats", ""), 80)
        summary_text = _trim(ex.get("summary", ""), 180)
        top_picks_text = _trim(ex.get("top_picks", ""), 260)
        index_text = _trim(ex.get("index", ""), 260)
        combined = _trim(ex.get("compact_body") or markdown_body, 580)

        return {
            "title": {"value": _trim(title, 64)},
            "stats": {"value": stats_text or "点击卡片查看今日完整情报"},
            "summary": {"value": summary_text or combined[:180]},
            "top_picks": {"value": top_picks_text or "点击卡片查看 Top 3 必看与完整拆解"},
            "index": {"value": index_text or "点击底部查看全文"},
            # Fallback single-field key in case user creates a simple {{content.DATA}} template
            "content": {"value": combined},
        }

    def send(
        self,
        *,
        title: str,
        markdown_body: str,
        html_body: str,
        report_url: str = "",
        extra: dict[str, str] | None = None,
    ) -> PushResult:
        missing = []
        if not self.app_id:
            missing.append("WX_TEST_APP_ID")
        if not self.app_secret:
            missing.append("WX_TEST_APP_SECRET")
        if not self.template_id:
            missing.append("WX_TEST_TEMPLATE_ID")
        if not self.openids:
            missing.append("WX_TEST_OPENIDS")
        if missing:
            return PushResult(
                channel=self.name,
                success=False,
                detail=f"缺少微信测试号配置: {', '.join(missing)}",
            )

        token = self._get_access_token()
        tpl_data = self._build_template_data(
            title=title,
            markdown_body=markdown_body,
            extra=extra,
        )

        failures: list[str] = []
        sent_count = 0
        for openid in self.openids:
            payload: dict[str, Any] = {
                "touser": openid,
                "template_id": self.template_id,
                "data": tpl_data,
            }
            if report_url:
                payload["url"] = report_url

            resp = httpx.post(
                self.send_url,
                params={"access_token": token},
                json=payload,
                timeout=15.0,
                verify=self.verify_ssl,
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("errcode") == 0:
                sent_count += 1
            else:
                failures.append(f"{openid}: errcode={data.get('errcode')} {data.get('errmsg')}")

        if failures:
            return PushResult(
                channel=self.name,
                success=False,
                detail=f"成功 {sent_count}/{len(self.openids)}，失败: {'; '.join(failures)}",
            )
        return PushResult(
            channel=self.name,
            success=True,
            detail=f"已通过微信官方测试号模板消息推送给 {sent_count} 位接收人。",
        )
