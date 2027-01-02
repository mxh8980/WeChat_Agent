from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class PushResult:
    channel: str
    success: bool
    detail: str


class NotificationChannel(ABC):
    name: str = "base"

    @abstractmethod
    def send(
        self,
        *,
        title: str,
        markdown_body: str,
        html_body: str,
        report_url: str = "",
        extra: dict[str, str] | None = None,
    ) -> PushResult:
        raise NotImplementedError
