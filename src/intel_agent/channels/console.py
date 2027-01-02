from __future__ import annotations

from intel_agent.channels.base import NotificationChannel, PushResult


class ConsoleChannel(NotificationChannel):
    name = "console"

    def send(
        self,
        *,
        title: str,
        markdown_body: str,
        html_body: str,
        report_url: str = "",
        extra: dict[str, str] | None = None,
    ) -> PushResult:
        print("=" * 64)
        print(f"[CONSOLE PREVIEW] {title}")
        print("=" * 64)
        print(markdown_body)
        print("=" * 64)
        return PushResult(channel=self.name, success=True, detail="Printed to console.")
