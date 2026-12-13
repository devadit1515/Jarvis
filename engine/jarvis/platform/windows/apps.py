"""Start-menu app index (desktop .lnk and Store apps alike) via Get-StartApps,
launched through shell:AppsFolder so both kinds start the same way."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time

from jarvis.actuators.apps import AppEntry, AppIndex

log = logging.getLogger(__name__)

_CREATE_NO_WINDOW = 0x08000000
_REFRESH_SECONDS = 600


class WindowsAppLauncher:
    def __init__(self) -> None:
        self._index: AppIndex | None = None
        self._built_at = 0.0

    def index(self, refresh: bool = False) -> AppIndex:
        if refresh or self._index is None or time.monotonic() - self._built_at > _REFRESH_SECONDS:
            self._index = AppIndex(self._scan())
            self._built_at = time.monotonic()
        return self._index

    def _scan(self) -> list[AppEntry]:
        cmd = [
            "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress",
        ]  # fmt: skip
        try:
            out = subprocess.run(cmd, capture_output=True, timeout=20, creationflags=_CREATE_NO_WINDOW).stdout
            data = json.loads(out.decode("utf-8", "replace") or "[]")
        except (subprocess.SubprocessError, ValueError, OSError) as e:
            log.warning("app scan failed: %s", e)
            return []
        if isinstance(data, dict):
            data = [data]
        return [AppEntry(d["Name"], d["AppID"]) for d in data if d.get("Name") and d.get("AppID")]

    def launch(self, entry: AppEntry) -> None:
        # explorer resolves AppIDs for Store apps and desktop shortcuts alike
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{entry.app_id}"], creationflags=_CREATE_NO_WINDOW)

    @staticmethod
    def open_uri(uri: str) -> None:
        os.startfile(uri)  # type: ignore[attr-defined]
