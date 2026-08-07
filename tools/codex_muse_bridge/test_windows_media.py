import unittest

from windows_media import (
    MEDIA_REASON_DICTATION,
    MEDIA_REASON_LIVE,
    PLAYBACK_PAUSED,
    PLAYBACK_PLAYING,
    WindowsMediaPauseController,
)


class FakeSession:
    def __init__(
        self,
        source_id: str,
        status: int,
        *,
        pause_success: bool = True,
        play_success: bool = True,
    ):
        self.source_id = source_id
        self.status = status
        self.pause_success = pause_success
        self.play_success = play_success
        self.pause_calls = 0
        self.play_calls = 0


class FakeBackend:
    def __init__(self, sessions: list[FakeSession]):
        self.items = sessions

    async def sessions(self) -> list[FakeSession]:
        return self.items

    @staticmethod
    def source_id(session: FakeSession) -> str:
        return session.source_id

    @staticmethod
    def playback_status(session: FakeSession) -> int:
        return session.status

    @staticmethod
    def can_pause(_session: FakeSession) -> bool:
        return True

    @staticmethod
    def can_play(_session: FakeSession) -> bool:
        return True

    @staticmethod
    async def pause(session: FakeSession) -> bool:
        session.pause_calls += 1
        if session.pause_success:
            session.status = PLAYBACK_PAUSED
            return True
        return False

    @staticmethod
    async def play(session: FakeSession) -> bool:
        session.play_calls += 1
        if session.play_success:
            session.status = PLAYBACK_PLAYING
            return True
        return False


class DelayedBackend(FakeBackend):
    def __init__(self, sessions: list[FakeSession]):
        super().__init__(sessions)
        self.pending_pause_checks = 0
        self.pending_play_checks = 0

    def playback_status(self, session: FakeSession) -> int:
        if self.pending_pause_checks:
            self.pending_pause_checks -= 1
            if not self.pending_pause_checks:
                session.status = PLAYBACK_PAUSED
        elif self.pending_play_checks:
            self.pending_play_checks -= 1
            if not self.pending_play_checks:
                session.status = PLAYBACK_PLAYING
        return session.status

    async def pause(self, session: FakeSession) -> bool:
        session.pause_calls += 1
        self.pending_pause_checks = 3
        return True

    async def play(self, session: FakeSession) -> bool:
        session.play_calls += 1
        self.pending_play_checks = 3
        return True


class WindowsMediaPauseControllerTests(unittest.TestCase):
    def make_controller(
        self, sessions: list[FakeSession]
    ) -> WindowsMediaPauseController:
        controller = WindowsMediaPauseController(FakeBackend(sessions))
        self.addCleanup(controller.close)
        return controller

    def set_reason(
        self,
        controller: WindowsMediaPauseController,
        reason: str,
        active: bool,
    ) -> None:
        self.assertTrue(controller.set_reason(reason, active, wait=True))

    def test_playing_deezer_is_paused_then_resumed(self) -> None:
        deezer = FakeSession("Deezer.exe", PLAYBACK_PLAYING)
        controller = self.make_controller([deezer])

        self.set_reason(controller, MEDIA_REASON_DICTATION, True)
        self.assertEqual(deezer.status, PLAYBACK_PAUSED)
        self.assertEqual(deezer.pause_calls, 1)
        self.assertEqual(
            controller.diagnostic_payload()["paused_sessions"], ["Deezer.exe"]
        )

        self.set_reason(controller, MEDIA_REASON_DICTATION, False)
        self.assertEqual(deezer.status, PLAYBACK_PLAYING)
        self.assertEqual(deezer.play_calls, 1)

    def test_media_already_paused_is_never_resumed(self) -> None:
        deezer = FakeSession("Deezer.exe", PLAYBACK_PAUSED)
        controller = self.make_controller([deezer])

        self.set_reason(controller, MEDIA_REASON_LIVE, True)
        self.set_reason(controller, MEDIA_REASON_LIVE, False)

        self.assertEqual(deezer.pause_calls, 0)
        self.assertEqual(deezer.play_calls, 0)

    def test_overlap_resumes_only_after_last_voice_reason(self) -> None:
        deezer = FakeSession("Deezer.exe", PLAYBACK_PLAYING)
        controller = self.make_controller([deezer])

        self.set_reason(controller, MEDIA_REASON_DICTATION, True)
        self.set_reason(controller, MEDIA_REASON_LIVE, True)
        self.set_reason(controller, MEDIA_REASON_DICTATION, False)
        self.assertEqual(deezer.play_calls, 0)

        self.set_reason(controller, MEDIA_REASON_LIVE, False)
        self.assertEqual(deezer.play_calls, 1)
        self.assertEqual(deezer.pause_calls, 1)

    def test_failed_pause_is_not_remembered_for_resume(self) -> None:
        deezer = FakeSession("Deezer.exe", PLAYBACK_PLAYING, pause_success=False)
        controller = self.make_controller([deezer])

        self.set_reason(controller, MEDIA_REASON_LIVE, True)
        self.set_reason(controller, MEDIA_REASON_LIVE, False)

        self.assertEqual(deezer.pause_calls, 1)
        self.assertEqual(deezer.play_calls, 0)

    def test_manual_stop_after_our_pause_is_respected(self) -> None:
        deezer = FakeSession("Deezer.exe", PLAYBACK_PLAYING)
        controller = self.make_controller([deezer])

        self.set_reason(controller, MEDIA_REASON_DICTATION, True)
        deezer.status = 3  # STOPPED by the user/player while the mic is active.
        self.set_reason(controller, MEDIA_REASON_DICTATION, False)

        self.assertEqual(deezer.play_calls, 0)

    def test_ambiguous_browser_media_is_left_untouched(self) -> None:
        chrome = FakeSession("chrome.exe", PLAYBACK_PLAYING)
        edge = FakeSession("msedge.exe", PLAYBACK_PLAYING)
        controller = self.make_controller([chrome, edge])

        self.set_reason(controller, MEDIA_REASON_LIVE, True)
        self.set_reason(controller, MEDIA_REASON_LIVE, False)

        self.assertEqual(chrome.pause_calls, 0)
        self.assertEqual(edge.pause_calls, 0)

    def test_named_deezer_wins_when_another_player_is_active(self) -> None:
        deezer = FakeSession("Deezer.Deezer_abc!App", PLAYBACK_PLAYING)
        browser = FakeSession("chrome.exe", PLAYBACK_PLAYING)
        controller = self.make_controller([browser, deezer])

        self.set_reason(controller, MEDIA_REASON_LIVE, True)

        self.assertEqual(deezer.pause_calls, 1)
        self.assertEqual(browser.pause_calls, 0)

    def test_codex_media_session_is_never_paused(self) -> None:
        codex = FakeSession("ChatGPT.exe", PLAYBACK_PLAYING)
        controller = self.make_controller([codex])

        self.set_reason(controller, MEDIA_REASON_LIVE, True)

        self.assertEqual(codex.pause_calls, 0)

    def test_waits_for_delayed_windows_pause_and_playback_status(self) -> None:
        deezer = FakeSession("chrome.exe", PLAYBACK_PLAYING)
        controller = WindowsMediaPauseController(DelayedBackend([deezer]))
        self.addCleanup(controller.close)

        self.set_reason(controller, MEDIA_REASON_DICTATION, True)
        self.assertEqual(deezer.status, PLAYBACK_PAUSED)

        self.set_reason(controller, MEDIA_REASON_DICTATION, False)
        self.assertEqual(deezer.status, PLAYBACK_PLAYING)
        self.assertEqual(deezer.pause_calls, 1)
        self.assertEqual(deezer.play_calls, 1)


if __name__ == "__main__":
    unittest.main()
