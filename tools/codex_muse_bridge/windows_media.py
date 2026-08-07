"""Safe Windows media pause/resume support for Codex Muse voice features."""

from __future__ import annotations

import asyncio
import queue
import threading
from dataclasses import dataclass
from typing import Any, Protocol


PLAYBACK_PLAYING = 4
PLAYBACK_PAUSED = 5
PLAYBACK_TRANSITION_TIMEOUT_SECONDS = 2.0
PLAYBACK_TRANSITION_POLL_SECONDS = 0.05
MEDIA_REASON_DICTATION = "dictation"
MEDIA_REASON_LIVE = "live"
MEDIA_REASONS = frozenset({MEDIA_REASON_DICTATION, MEDIA_REASON_LIVE})


class MediaSessionBackend(Protocol):
    async def sessions(self) -> list[Any]: ...

    def source_id(self, session: Any) -> str: ...

    def playback_status(self, session: Any) -> int: ...

    def can_pause(self, session: Any) -> bool: ...

    def can_play(self, session: Any) -> bool: ...

    async def pause(self, session: Any) -> bool: ...

    async def play(self, session: Any) -> bool: ...


class WinRTMediaSessionBackend:
    """Thin, lazy wrapper around Windows' GSMTC media-session API."""

    async def sessions(self) -> list[Any]:
        # Keep these imports lazy: missing optional Windows projections must not
        # prevent the pet bridge or its hardware controls from starting.
        from winrt.windows.media.control import (  # type: ignore[import-not-found]
            GlobalSystemMediaTransportControlsSessionManager,
        )

        manager = await GlobalSystemMediaTransportControlsSessionManager.request_async()
        return list(manager.get_sessions())

    @staticmethod
    def source_id(session: Any) -> str:
        return str(session.source_app_user_model_id or "unknown")

    @staticmethod
    def playback_status(session: Any) -> int:
        return int(session.get_playback_info().playback_status)

    @staticmethod
    def can_pause(session: Any) -> bool:
        return bool(session.get_playback_info().controls.is_pause_enabled)

    @staticmethod
    def can_play(session: Any) -> bool:
        return bool(session.get_playback_info().controls.is_play_enabled)

    @staticmethod
    async def pause(session: Any) -> bool:
        return bool(await session.try_pause_async())

    @staticmethod
    async def play(session: Any) -> bool:
        return bool(await session.try_play_async())


@dataclass
class _PausedSession:
    session: Any
    source_id: str


@dataclass
class _MediaCommand:
    reason: str | None
    active: bool
    stop: bool = False
    completed: threading.Event | None = None


class WindowsMediaPauseController:
    """Pause active Windows media and resume only what this controller paused.

    Commands run on one worker thread so Tk and the Codex keyboard path never
    block on a Windows Runtime call. Reasons are reference-counted by name:
    ending dictation cannot resume audio while Live voice is still active.
    """

    _EXCLUDED_SOURCE_PARTS = ("chatgpt", "codex", "openai")

    def __init__(
        self,
        backend: MediaSessionBackend | None = None,
        *,
        enabled: bool = True,
    ):
        self.backend = backend or WinRTMediaSessionBackend()
        self.enabled = bool(enabled)
        self._commands: queue.Queue[_MediaCommand] = queue.Queue()
        self._reasons: set[str] = set()
        self._paused: list[_PausedSession] = []
        self._state_lock = threading.Lock()
        self._available: bool | None = None
        self._last_error: str | None = None
        self._closed = False
        self._thread: threading.Thread | None = None
        if self.enabled:
            self._thread = threading.Thread(
                target=self._worker,
                name="codex-muse-media",
                daemon=True,
            )
            self._thread.start()

    def set_reason(
        self,
        reason: str,
        active: bool,
        *,
        wait: bool = False,
        timeout: float = 3.0,
    ) -> bool:
        if reason not in MEDIA_REASONS:
            raise ValueError(f"Unsupported media pause reason: {reason}")
        if not self.enabled or self._closed:
            return False
        completed = threading.Event() if wait else None
        self._commands.put(_MediaCommand(reason, bool(active), completed=completed))
        return completed.wait(timeout) if completed is not None else True

    def close(self, timeout: float = 3.0) -> None:
        if self._closed:
            return
        self._closed = True
        if not self.enabled or self._thread is None:
            return
        completed = threading.Event()
        self._commands.put(_MediaCommand(None, False, stop=True, completed=completed))
        completed.wait(timeout)
        self._thread.join(timeout=max(0.0, timeout))

    def diagnostic_payload(self) -> dict[str, Any]:
        with self._state_lock:
            return {
                "enabled": self.enabled,
                "available": self._available,
                "active_reasons": sorted(self._reasons),
                "paused_sessions": [entry.source_id for entry in self._paused],
                "last_error": self._last_error,
            }

    def _set_available(self, available: bool, error: Exception | str | None = None) -> None:
        message = str(error) if error else None
        should_report = False
        with self._state_lock:
            should_report = bool(message and message != self._last_error)
            self._available = available
            self._last_error = message
        if should_report:
            prefix = "Windows media control warning" if available else "Windows media control unavailable"
            print(
                f"{prefix}; Codex controls continue normally: {message}",
                flush=True,
            )

    def _worker(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            while True:
                command = self._commands.get()
                try:
                    if command.stop:
                        with self._state_lock:
                            self._reasons.clear()
                        loop.run_until_complete(self._resume_paused())
                        return
                    loop.run_until_complete(
                        self._set_reason_async(command.reason or "", command.active)
                    )
                except Exception as error:  # Never let media control kill the bridge.
                    self._set_available(False, error)
                finally:
                    if command.completed is not None:
                        command.completed.set()
                    self._commands.task_done()
        finally:
            loop.close()

    async def _set_reason_async(self, reason: str, active: bool) -> None:
        with self._state_lock:
            was_active = bool(self._reasons)
            if active:
                self._reasons.add(reason)
            else:
                self._reasons.discard(reason)
            is_active = bool(self._reasons)
        if not was_active and is_active:
            await self._pause_playing()
        elif was_active and not is_active:
            await self._resume_paused()

    @classmethod
    def _is_external_source(cls, source_id: str) -> bool:
        normalized = source_id.casefold()
        return not any(part in normalized for part in cls._EXCLUDED_SOURCE_PARTS)

    async def _pause_playing(self) -> None:
        # A previous interrupted cycle should never be replayed by a later one.
        with self._state_lock:
            self._paused.clear()
        try:
            sessions = await self.backend.sessions()
            self._set_available(True)
        except Exception as error:
            self._set_available(False, error)
            return

        candidates: list[_PausedSession] = []
        seen: set[str] = set()
        for session in sessions:
            try:
                source_id = self.backend.source_id(session)
                identity = f"{source_id}\0{id(session)}"
                if identity in seen or not self._is_external_source(source_id):
                    continue
                seen.add(identity)
                if (
                    self.backend.playback_status(session) != PLAYBACK_PLAYING
                    or not self.backend.can_pause(session)
                ):
                    continue
                candidates.append(_PausedSession(session, source_id))
            except Exception as error:
                # One stale browser tab must not prevent another valid media
                # session (for example Deezer) from being paused.
                self._set_available(True, error)

        deezer = [
            entry for entry in candidates if "deezer" in entry.source_id.casefold()
        ]
        selected = deezer if len(deezer) == 1 else candidates if len(candidates) == 1 else []
        if not selected and candidates:
            print(
                "Media pause skipped: several non-Codex sessions are playing and "
                "Deezer cannot be identified safely",
                flush=True,
            )

        paused: list[_PausedSession] = []
        for entry in selected:
            try:
                if await self.backend.pause(entry.session):
                    paused.append(entry)
                    if not await self._wait_for_status(
                        entry.session,
                        PLAYBACK_PAUSED,
                    ):
                        print(
                            f"Media pause accepted but state confirmation timed out: "
                            f"{entry.source_id}",
                            flush=True,
                        )
                    print(f"Paused media for Codex voice: {entry.source_id}", flush=True)
            except Exception as error:
                self._set_available(True, error)

        with self._state_lock:
            self._paused.extend(paused)

    async def _resume_paused(self) -> None:
        with self._state_lock:
            paused = self._paused[:]
            self._paused.clear()
        for entry in paused:
            try:
                # If the user resumed, stopped, or replaced the session while
                # speaking, respect that decision instead of toggling blindly.
                status = self.backend.playback_status(entry.session)
                if status == PLAYBACK_PLAYING:
                    # TryPauseAsync can return before Windows publishes PAUSED.
                    # Waiting here protects very short PTT taps from clearing
                    # the resume token while the late pause is still in flight.
                    await self._wait_for_status(entry.session, PLAYBACK_PAUSED)
                    status = self.backend.playback_status(entry.session)
                if status != PLAYBACK_PAUSED or not self.backend.can_play(entry.session):
                    continue
                if await self.backend.play(entry.session):
                    await self._wait_for_status(entry.session, PLAYBACK_PLAYING)
                    print(f"Resumed media after Codex voice: {entry.source_id}", flush=True)
            except Exception as error:
                self._set_available(True, error)

    async def _wait_for_status(
        self,
        session: Any,
        expected: int,
        timeout: float = PLAYBACK_TRANSITION_TIMEOUT_SECONDS,
    ) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            if self.backend.playback_status(session) == expected:
                return True
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(PLAYBACK_TRANSITION_POLL_SECONDS)
