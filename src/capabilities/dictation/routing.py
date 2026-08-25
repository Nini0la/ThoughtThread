from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class ApplicationDetector(Protocol):
    def detect(self) -> str | None: ...


@dataclass(frozen=True)
class DictationRoute:
    application: str | None
    mode: str
    focus_id: str | None = None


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
        focus_identity = getattr(self._app_detector, "focus_identity", None)
        focus_id = focus_identity() if focus_identity is not None else None
        if not application:
            return DictationRoute(None, self._default_mode, focus_id)
        normalized = application.lower()
        for rule in self._rules:
            if any(keyword in normalized for keyword in rule.keywords):
                return DictationRoute(application, rule.mode, focus_id)
        return DictationRoute(application, self._default_mode, focus_id)
