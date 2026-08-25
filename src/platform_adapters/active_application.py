from __future__ import annotations

import subprocess
from collections.abc import Callable


class MacActiveApplicationDetector:
    def __init__(
        self,
        run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self._run = run

    def detect(self) -> str | None:
        app_name = self._appkit_name()
        if app_name:
            return app_name

        try:
            result = self._run(
                [
                    "osascript",
                    "-e",
                    (
                        'tell application "System Events"\n'
                        "set p to first process whose frontmost is true\n"
                        "return name of p\n"
                        "end tell"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return result.stdout.strip() or None
        except Exception:  # noqa: BLE001 - unavailable app context is safe
            return None

    @staticmethod
    def focus_identity() -> str | None:
        try:
            from AppKit import NSWorkspace
            from Quartz import (
                CGWindowListCopyWindowInfo,
                kCGNullWindowID,
                kCGWindowLayer,
                kCGWindowListExcludeDesktopElements,
                kCGWindowListOptionOnScreenOnly,
                kCGWindowNumber,
                kCGWindowOwnerPID,
            )

            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            if app is None:
                return None
            process_id = int(app.processIdentifier())
            options = kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements
            windows = CGWindowListCopyWindowInfo(options, kCGNullWindowID) or []
            for window in windows:
                if (
                    int(window.get(kCGWindowOwnerPID, -1)) == process_id
                    and int(window.get(kCGWindowLayer, -1)) == 0
                ):
                    return f"{process_id}:{window.get(kCGWindowNumber)}"
            return str(process_id)
        except Exception:  # noqa: BLE001 - application name remains a safe fallback
            return None

    @staticmethod
    def _appkit_name() -> str | None:
        try:
            from AppKit import NSWorkspace

            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            name = app.localizedName() if app is not None else None
            return str(name) if name else None
        except Exception:  # noqa: BLE001 - AppleScript remains a safe fallback
            return None
