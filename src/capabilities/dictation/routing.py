from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class ApplicationDetector(Protocol):
    def detect(self) -> str | None: ...


@dataclass(frozen=True)
class DictationRoute:
    application: str | None
    mode: str


@dataclass(frozen=True)
class RouteRule:
    keywords: tuple[str, ...]
    mode: str


class ModeRouter:
    def __init__(
        self,
        app_detector: ApplicationDetector,
        *,
        default_mode: str = "clean_prose",
    ) -> None:
        self._app_detector = app_detector
        self._default_mode = default_mode
        self._rules = [
            RouteRule(("slack", "discord"), "casual_chat"),
            RouteRule(("gmail", "outlook", "mail"), "email"),
            RouteRule(
                (
                    "code",
                    "vscode",
                    "visual studio code",
                    "jetbrains",
                    "pycharm",
                ),
                "technical",
            ),
            RouteRule(("docs", "notion", "word", "pages"), "clean_prose"),
        ]

    def route(self) -> DictationRoute:
        application = self._app_detector.detect()
        if not application:
            return DictationRoute(None, self._default_mode)
        normalized = application.lower()
        for rule in self._rules:
            if any(keyword in normalized for keyword in rule.keywords):
                return DictationRoute(application, rule.mode)
        return DictationRoute(application, self._default_mode)
