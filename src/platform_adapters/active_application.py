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
        try:
            result = self._run(
                [
                    "osascript",
                    "-e",
                    (
                        'tell application "System Events"\n'
                        "set p to first process whose frontmost is true\n"
                        "set appName to name of p\n"
                        'set windowName to ""\n'
                        "try\n"
                        "set windowName to name of front window of p\n"
                        "end try\n"
                        'return appName & " | " & windowName\n'
                        "end tell"
                    ),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            context = result.stdout.strip()
            return context or app_name
        except Exception:  # noqa: BLE001 - AppKit result remains a valid fallback
            return app_name

    @staticmethod
    def _appkit_name() -> str | None:
        try:
            from AppKit import NSWorkspace

            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            name = app.localizedName() if app is not None else None
            return str(name) if name else None
        except Exception:  # noqa: BLE001 - AppleScript remains available
            return None
