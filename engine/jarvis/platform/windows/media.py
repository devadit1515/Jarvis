"""System Media Transport Controls: now playing and transport for Spotify,
browser tabs and any other app that publishes a media session. Falls back to
media keys when SMTC is unavailable."""

from __future__ import annotations

import logging
from dataclasses import dataclass

log = logging.getLogger(__name__)

_STATUS = {0: "closed", 1: "opened", 2: "changing", 3: "stopped", 4: "playing", 5: "paused"}


@dataclass
class NowPlaying:
    app: str
    title: str
    artist: str
    status: str

    def describe(self) -> str:
        who = f" by {self.artist}" if self.artist else ""
        return f"{self.status}: '{self.title}'{who} in {self.app}"


def _app_name(aumid: str) -> str:
    a = aumid.lower()
    for key, name in (("spotify", "Spotify"), ("chrome", "Chrome"), ("msedge", "Edge"), ("firefox", "Firefox")):
        if key in a:
            return name
    return aumid.split("!")[0] or "an app"


class WindowsMedia:
    def __init__(self, key_tap=None) -> None:
        self._key_tap = key_tap  # fallback: callable(key_name)

    async def _manager(self):
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Mgr

        return await Mgr.request_async()

    async def _sessions(self):
        mgr = await self._manager()
        current = mgr.get_current_session()
        sessions = list(mgr.get_sessions())
        if current is not None:
            sessions = [current] + [s for s in sessions if s.source_app_user_model_id != current.source_app_user_model_id]
        return sessions

    async def now_playing(self) -> list[NowPlaying]:
        out = []
        try:
            for s in await self._sessions():
                props = await s.try_get_media_properties_async()
                status = _STATUS.get(int(s.get_playback_info().playback_status), "unknown")
                out.append(NowPlaying(_app_name(s.source_app_user_model_id), props.title or "", props.artist or "", status))
        except Exception as e:
            log.warning("SMTC query failed: %s", e)
        return out

    async def control(self, action: str, app: str | None = None) -> str:
        methods = {
            "play": "try_play_async",
            "pause": "try_pause_async",
            "toggle": "try_toggle_play_pause_async",
            "next": "try_skip_next_async",
            "previous": "try_skip_previous_async",
        }
        if action not in methods:
            raise ValueError(f"action must be one of {sorted(methods)}")
        try:
            sessions = await self._sessions()
            if app:
                sessions = [s for s in sessions if app.lower() in s.source_app_user_model_id.lower()] or sessions
            if sessions:
                ok = await getattr(sessions[0], methods[action])()
                if ok:
                    return f"{action} sent to {_app_name(sessions[0].source_app_user_model_id)}"
        except Exception as e:
            log.warning("SMTC control failed, using media keys: %s", e)
        if self._key_tap:
            key = {"play": "playpause", "pause": "playpause", "toggle": "playpause", "next": "nexttrack",
                   "previous": "prevtrack"}[action]  # fmt: skip
            self._key_tap(key)
            return f"{action} sent with the media key"
        return "no media session found"
