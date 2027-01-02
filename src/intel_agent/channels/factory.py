from __future__ import annotations

from intel_agent.channels.base import NotificationChannel
from intel_agent.channels.console import ConsoleChannel
from intel_agent.channels.pushplus import PushPlusChannel
from intel_agent.channels.serverchan import ServerChanChannel
from intel_agent.channels.wecom import WeComAppChannel
from intel_agent.channels.wx_test import WeChatTestAccountChannel
from intel_agent.channels.wxpusher import WxPusherChannel
from intel_agent.config import AppConfig


def create_channel(cfg: AppConfig, override: str | None = None) -> NotificationChannel:
    name = (override or cfg.env.push_channel or "console").strip().lower()
    verify_ssl = cfg.env.http_verify_ssl
    if name == "wx_test":
        return WeChatTestAccountChannel(
            app_id=cfg.env.wx_test_app_id,
            app_secret=cfg.env.wx_test_app_secret,
            template_id=cfg.env.wx_test_template_id,
            openids=cfg.env.wx_test_openids,
            verify_ssl=verify_ssl,
        )
    if name == "wxpusher":
        return WxPusherChannel(
            app_token=cfg.env.wxpusher_app_token,
            uids=cfg.env.wxpusher_uids,
            verify_ssl=verify_ssl,
        )
    if name == "pushplus":
        return PushPlusChannel(
            token=cfg.env.pushplus_token,
            topic=cfg.env.pushplus_topic,
            verify_ssl=verify_ssl,
        )
    if name == "serverchan":
        return ServerChanChannel(
            sendkey=cfg.env.serverchan_sendkey,
            verify_ssl=verify_ssl,
        )
    if name == "wecom":
        return WeComAppChannel(
            corp_id=cfg.env.wecom_corp_id,
            agent_id=cfg.env.wecom_agent_id,
            secret=cfg.env.wecom_secret,
            to_user=cfg.env.wecom_to_user,
            verify_ssl=verify_ssl,
        )
    if name == "console":
        return ConsoleChannel()
    raise ValueError(
        f"Unsupported PUSH_CHANNEL '{name}'. Expected one of: wx_test, wxpusher, pushplus, serverchan, wecom, console."
    )
