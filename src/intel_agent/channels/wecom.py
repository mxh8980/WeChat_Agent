from __future__ import annotations

import httpx

from intel_agent.channels.base import NotificationChannel, PushResult


def _chunk_utf8(text: str, max_bytes: int = 1900) -> list[str]:
    """WeCom text messages have a 2048-byte UTF-8 limit; split safely on line boundaries."""
    chunks: list[str] = []
    cur_lines: list[str] = []
    cur_size = 0
    for line in text.splitlines():
        line_bytes = len((line + "\n").encode("utf-8"))
        if cur_lines and cur_size + line_bytes > max_bytes:
            chunks.append("\n".join(cur_lines))
            cur_lines = [line]
            cur_size = line_bytes
        else:
            cur_lines.append(line)
            cur_size += line_bytes
    if cur_lines:
        chunks.append("\n".join(cur_lines))
    return chunks or [""]


class WeComAppChannel(NotificationChannel):
    """
    Phase A channel: Enterprise WeChat self-built App push.
    Delivers directly into personal WeChat via the official WeCom WeChat Plugin (微信插件).
    """

    name = "wecom"
    token_url = "https://qyapi.weixin.qq.com/cgi-bin/gettoken"
    send_url = "https://qyapi.weixin.qq.com/cgi-bin/message/send"

    def __init__(
        self,
        corp_id: str,
        agent_id: str,
        secret: str,
        to_user: str = "@all",
        verify_ssl: bool = True,
    ) -> None:
        self.corp_id = corp_id
        self.agent_id = agent_id
        self.secret = secret
        self.to_user = to_user or "@all"
        self.verify_ssl = verify_ssl

    def _get_access_token(self) -> str:
        resp = httpx.get(
            self.token_url,
            params={"corpid": self.corp_id, "corpsecret": self.secret},
            timeout=15.0,
            verify=self.verify_ssl,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("errcode") != 0 or not data.get("access_token"):
            raise RuntimeError(f"WeCom gettoken failed: {data}")
        return str(data["access_token"])

    def send(
        self,
        *,
        title: str,
        markdown_body: str,
        html_body: str,
        report_url: str = "",
        extra: dict[str, str] | None = None,
    ) -> PushResult:
        if not (self.corp_id and self.agent_id and self.secret):
            return PushResult(
                channel=self.name,
                success=False,
                detail="缺少 WECOM_CORP_ID / WECOM_AGENT_ID / WECOM_SECRET 配置。",
            )
        token = self._get_access_token()
        # Note: WeCom's personal WeChat plugin renders `text` cleanly (unlike `markdown` which only renders inside WeCom App).
        chunks = _chunk_utf8(markdown_body, max_bytes=1900)
        for idx, chunk in enumerate(chunks, start=1):
            body = f"{chunk}\n({idx}/{len(chunks)})" if len(chunks) > 1 else chunk
            payload = {
                "touser": self.to_user,
                "msgtype": "text",
                "agentid": int(self.agent_id),
                "text": {"content": body},
                "safe": 0,
            }
            resp = httpx.post(
                self.send_url,
                params={"access_token": token},
                json=payload,
                timeout=15.0,
                verify=self.verify_ssl,
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("errcode") != 0:
                return PushResult(
                    channel=self.name,
                    success=False,
                    detail=f"WeCom send failed on chunk {idx}: {data}",
                )

        return PushResult(
            channel=self.name,
            success=True,
            detail=f"已通过企业微信应用推送（共 {len(chunks)} 条分段消息）。",
        )
