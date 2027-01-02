from __future__ import annotations

import httpx

from intel_agent.channels.wx_test import WeChatTestAccountChannel


def test_wx_test_channel_missing_config():
    ch = WeChatTestAccountChannel(app_id="", app_secret="sec", template_id="", openids=[])
    res = ch.send(title="t", markdown_body="m", html_body="")
    assert res.success is False
    assert "WX_TEST_APP_ID" in res.detail
    assert "WX_TEST_TEMPLATE_ID" in res.detail
    assert "WX_TEST_OPENIDS" in res.detail


def test_wx_test_channel_sends_template_with_url(monkeypatch):
    calls: list[tuple[str, dict]] = []

    class FakeResp:
        def __init__(self, payload: dict):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    def fake_get(url, params=None, **kwargs):
        calls.append(("GET", {"url": url, "params": params}))
        return FakeResp({"access_token": "tok_123", "expires_in": 7200})

    def fake_post(url, params=None, json=None, **kwargs):
        calls.append(("POST", {"url": url, "params": params, "json": json}))
        return FakeResp({"errcode": 0, "errmsg": "ok", "msgid": 1001})

    monkeypatch.setattr(httpx, "get", fake_get)
    monkeypatch.setattr(httpx, "post", fake_post)

    ch = WeChatTestAccountChannel(
        app_id="wx123",
        app_secret="sec456",
        template_id="tpl789",
        openids=["openid_a", "openid_b"],
    )
    res = ch.send(
        title="每日情报 2026-12-31",
        markdown_body="fallback body",
        html_body="",
        report_url="https://mxh8980.github.io/WeChat_Agent/reports/2026-12-31.html",
        extra={
            "stats": "精选 9 条（AI 5 / 具身 4）",
            "summary": "今日两大方向关键进展摘要。",
            "top_picks": "1. [A1] 测试必看",
            "index": "AI(5条)：A1 测试",
        },
    )

    assert res.success is True
    assert len(calls) == 3  # 1 GET token + 2 POST send
    first_post = calls[1][1]["json"]
    assert first_post["touser"] == "openid_a"
    assert first_post["template_id"] == "tpl789"
    assert first_post["url"] == "https://mxh8980.github.io/WeChat_Agent/reports/2026-12-31.html"
    assert first_post["data"]["stats"]["value"] == "精选 9 条（AI 5 / 具身 4）"
    assert "A1" in first_post["data"]["top_picks"]["value"]
