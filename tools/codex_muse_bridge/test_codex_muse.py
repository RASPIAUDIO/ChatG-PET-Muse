import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw, ImageStat

from codex_muse import (
    BACKGROUND_RAISE_FLAGS,
    BridgeInstanceMutex,
    BridgeStatus,
    CODEX_ACTIONS,
    HotkeyRetryController,
    NativeMuseRuntime,
    NativeWindowInfo,
    NATIVE_MOVE_FLAGS,
    NATIVE_OVERLAY_PROCESS,
    SWP_ASYNCWINDOWPOS,
    SWP_NOMOVE,
    SWP_NOACTIVATE,
    SWP_NOOWNERZORDER,
    SWP_NOSIZE,
    SWP_NOZORDER,
    VK_CONTROL,
    VK_F13,
    VK_MENU,
    VK_OEM_4,
    VK_OEM_6,
    VK_SHIFT,
    WindowsCodexHotkeys,
    CodexOverlayMirror,
    CodexNativeOverlayController,
    CodexPetSelection,
    CodexRealtimeState,
    CodexSessionState,
    Monitor,
    PetWindow,
    bridge_mutex_name,
    background_insert_after,
    bubble_crop_for_overlay,
    choose_monitor,
    choose_native_overlay_position,
    find_muse_monitor,
    parse_args,
    pet_blue_bbox,
    pet_color_bbox,
    native_center_anchor,
    native_mascot_size,
    read_codex_desktop_settings,
    read_codex_native_anchor,
    render_realtime_orb,
    render_text_bubble,
    is_codex_native_overlay,
    main,
    rect_is_contained_by_monitor,
    shortcut_key_events,
    visible_assistant_text,
)


class BridgeModeTests(unittest.TestCase):
    def test_native_overlay_is_the_default(self) -> None:
        args = parse_args([])

        self.assertEqual(args.display_mode, "native")
        self.assertFalse(args.overlay_mirror)

    def test_legacy_render_modes_are_explicit_and_aliases_stay_compatible(self) -> None:
        self.assertEqual(
            parse_args(["--display-mode", "independent"]).display_mode,
            "independent",
        )
        self.assertEqual(
            parse_args(["--display-mode", "screen-mirror"]).display_mode,
            "screen-mirror",
        )
        self.assertEqual(parse_args(["--overlay-mirror"]).display_mode, "screen-mirror")
        self.assertTrue(parse_args(["--overlay-mirror"]).overlay_mirror)
        self.assertEqual(parse_args(["--no-overlay-mirror"]).display_mode, "independent")
        self.assertFalse(parse_args(["--no-overlay-mirror"]).overlay_mirror)

    def test_preview_rejects_native_mode(self) -> None:
        with self.assertRaises(SystemExit):
            parse_args(["--preview"])
        self.assertTrue(
            parse_args(["--display-mode", "independent", "--preview"]).preview
        )

    def test_native_main_does_not_load_assets_or_local_state_trackers(self) -> None:
        monitor = Monitor(1, r"\\.\DISPLAY9", 1920, 0, 320, 240, False)
        with tempfile.TemporaryDirectory() as directory:
            status_path = Path(directory) / "status.json"
            with (
                patch("codex_muse.BridgeInstanceMutex") as mutex,
                patch("codex_muse.enumerate_monitors", return_value=[monitor]),
                patch("codex_muse.NativeMuseRuntime") as runtime,
                patch(
                    "codex_muse.locate_codex_asar",
                    side_effect=AssertionError("native mode loaded app.asar"),
                ) as locate_asar,
                patch(
                    "codex_muse.CodexSessionState",
                    side_effect=AssertionError("native mode created local task state"),
                ),
                patch(
                    "codex_muse.CodexRealtimeState",
                    side_effect=AssertionError("native mode created local realtime state"),
                ),
            ):
                self.assertEqual(
                    main(["--status-file", str(status_path), "--dry-run-actions"]),
                    0,
                )

            mutex.return_value.acquire.assert_called_once()
            mutex.return_value.close.assert_called_once()
            runtime.return_value.run.assert_called_once()
            locate_asar.assert_not_called()
            payload = json.loads(status_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["display_mode"], "native")

    def test_status_file_can_be_overridden(self) -> None:
        expected = Path("runtime-status.json")
        self.assertEqual(parse_args(["--status-file", str(expected)]).status_file, expected)

    def test_independent_mode_follows_the_selected_pet(self) -> None:
        codex = Image.new("RGBA", (192, 208), (60, 110, 220, 255))
        hoots = Image.new("RGBA", (192, 208), (225, 105, 25, 255))
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.toml"
            config.write_text(
                '[desktop]\nselected-avatar-id = "codex"\n',
                encoding="utf-8",
            )
            selection = CodexPetSelection(
                {"codex": codex, "hoots": hoots},
                config,
                "codex",
            )
            self.assertIsNone(selection.poll(force=True))

            config.write_text(
                '[desktop]\nselected-avatar-id = "hoots"\n',
                encoding="utf-8",
            )
            selected = selection.poll(force=True)

            self.assertIsNotNone(selected)
            self.assertEqual(selected[0], "hoots")
            self.assertIs(selected[1], hoots)


class MonitorSelectionTests(unittest.TestCase):
    def test_selects_exact_muse_display_over_other_secondary_monitors(self) -> None:
        monitors = [
            Monitor(0, r"\\.\DISPLAY1", 0, 0, 2560, 1440, True),
            Monitor(1, r"\\.\DISPLAY2", 2560, 0, 1920, 1080, False),
            Monitor(2, r"\\.\DISPLAY3", 4480, 0, 320, 240, False),
        ]

        self.assertEqual(find_muse_monitor(monitors), monitors[2])

    def test_waits_instead_of_using_an_unrelated_secondary_monitor(self) -> None:
        monitors = [
            Monitor(0, r"\\.\DISPLAY1", 0, 0, 2560, 1440, True),
            Monitor(1, r"\\.\DISPLAY2", 2560, 0, 1920, 1080, False),
        ]

        self.assertIsNone(choose_monitor(monitors, requested=None, preview=False))

    def test_reconnects_by_size_if_windows_changes_the_display_name(self) -> None:
        monitor = Monitor(1, r"\\.\DISPLAY4", 2560, 0, 320, 240, False)

        self.assertEqual(
            find_muse_monitor([monitor], preferred_name=r"\\.\DISPLAY2"),
            monitor,
        )

    def test_reassigned_preferred_name_never_selects_the_primary_display(self) -> None:
        monitors = [
            Monitor(0, r"\\.\DISPLAY2", 0, 0, 1920, 1080, True),
            Monitor(1, r"\\.\DISPLAY4", 1920, 0, 320, 240, False),
        ]

        self.assertEqual(
            find_muse_monitor(monitors, preferred_name=r"\\.\DISPLAY2"),
            monitors[1],
        )

    def test_explicit_missing_monitor_waits_for_reconnect(self) -> None:
        primary = Monitor(0, r"\\.\DISPLAY1", 0, 0, 1920, 1080, True)

        self.assertIsNone(choose_monitor([primary], requested=2, preview=False))


def native_window(
    *,
    hwnd: int = 100,
    rect: tuple[int, int, int, int] = (100, 100, 613, 600),
    visible: bool = True,
    iconic: bool = False,
    title: str = "Codex",
    class_name: str = "Chrome_WidgetWin_1",
    process_path: str | None = rf"C:\Program Files\Codex\{NATIVE_OVERLAY_PROCESS}",
    style: int = 0x04000000,
    ex_style: int = 0x00000088,
) -> NativeWindowInfo:
    return NativeWindowInfo(
        hwnd=hwnd,
        pid=4000 + hwnd,
        title=title,
        class_name=class_name,
        process_path=process_path,
        rect=rect,
        visible=visible,
        iconic=iconic,
        style=style,
        ex_style=ex_style,
    )


class NativeOverlayLocatorTests(unittest.TestCase):
    def test_native_move_flags_preserve_size_z_order_and_focus(self) -> None:
        self.assertEqual(
            NATIVE_MOVE_FLAGS,
            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS,
        )

    def test_background_raise_flags_preserve_geometry_and_focus(self) -> None:
        self.assertEqual(
            BACKGROUND_RAISE_FLAGS,
            SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOOWNERZORDER,
        )

    def test_strict_identity_accepts_hidden_toolwindow_and_rejects_main_window(self) -> None:
        self.assertTrue(is_codex_native_overlay(native_window(visible=False)))
        self.assertFalse(
            is_codex_native_overlay(
                native_window(
                    title="ChatGPT",
                    style=0x00C00000,
                    ex_style=0,
                )
            )
        )
        self.assertFalse(
            is_codex_native_overlay(native_window(process_path=r"C:\Other\Codex.exe"))
        )

    def test_future_main_window_titled_codex_is_still_rejected(self) -> None:
        self.assertFalse(
            is_codex_native_overlay(
                native_window(style=0x15C70000, ex_style=0x00240100)
            )
        )

    def test_identity_survives_electron_style_changes(self) -> None:
        self.assertTrue(is_codex_native_overlay(native_window(style=0x00C00000)))
        self.assertTrue(is_codex_native_overlay(native_window(ex_style=0)))

    def test_background_is_inserted_below_any_native_pet_z_order(self) -> None:
        topmost = native_window(hwnd=100, ex_style=0x00000008)
        normal = native_window(hwnd=200, ex_style=0)

        self.assertEqual(background_insert_after(topmost), 0)
        self.assertEqual(background_insert_after(normal), normal.hwnd)


class NativeOverlayPlacementTests(unittest.TestCase):
    class FakeApi:
        def __init__(
            self,
            windows: list[NativeWindowInfo],
            running: bool = False,
        ):
            self.windows = windows
            self.running = running
            self.moves: list[tuple[int, int, int]] = []

        def enumerate_windows(self) -> list[NativeWindowInfo]:
            return list(self.windows)

        def move_window(self, hwnd: int, x: int, y: int) -> bool:
            self.moves.append((hwnd, x, y))
            return True

        def codex_is_running(self) -> bool:
            return self.running

    def setUp(self) -> None:
        self.primary = Monitor(0, r"\\.\DISPLAY1", 0, 0, 1920, 1080, True)
        self.muse = Monitor(1, r"\\.\DISPLAY2", 1920, 0, 320, 240, False)
        self.monitors = [self.primary, self.muse]

    @staticmethod
    def write_native_state(
        path: Path,
        *,
        relative_anchor: tuple[int, int],
        stored_origin: tuple[int, int] = (1463, 0),
    ) -> None:
        stored_left, stored_top = stored_origin
        relative_x, relative_y = relative_anchor
        path.write_text(
            json.dumps(
                {
                    "electron-avatar-overlay-bounds": {
                        "x": stored_left + relative_x,
                        "y": stored_top + relative_y,
                        "displayBounds": {
                            "x": stored_left,
                            "y": stored_top,
                            "width": 320,
                            "height": 240,
                        },
                        "byResolution": {
                            "320x240": {
                                "x": stored_left + relative_x,
                                "y": stored_top + relative_y,
                                "displayBounds": {
                                    "x": stored_left,
                                    "y": stored_top,
                                    "width": 320,
                                    "height": 240,
                                },
                                "displayId": 1271861430,
                                "placement": "bottom-start",
                            }
                        },
                    }
                }
            ),
            encoding="utf-8",
        )

    @staticmethod
    def write_native_config(path: Path, pet_size: int = 136) -> None:
        path.write_text(
            "[desktop]\n"
            f"avatar-overlay-mascot-width-px = {pet_size}\n",
            encoding="utf-8",
        )

    def test_native_mascot_geometry_uses_codex_aspect_ratio_and_raised_anchor(self) -> None:
        self.assertEqual(native_mascot_size(136), (136, 148))
        self.assertEqual(
            native_center_anchor(Monitor(1, "muse", 0, 0, 320, 240, False), 136),
            (92, 13),
        )
        self.assertEqual(native_center_anchor(self.muse, 136), (92, 13))
        self.assertEqual(
            native_center_anchor(Monitor(1, "scaled", 0, 0, 640, 480, False), 136),
            (252, 97),
        )
        self.assertEqual(native_center_anchor(self.muse, 224), (48, 0))

    def test_native_anchor_remaps_stale_absolute_coordinates_by_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / ".codex-global-state.json"
            self.write_native_state(
                state,
                relative_anchor=(145, 8),
                stored_origin=(1463, 0),
            )

            self.assertEqual(read_codex_native_anchor(state, self.muse), (145, 8))

    def test_contained_overlay_is_nudged_once_then_waits_for_state_update(self) -> None:
        now = [10.0]
        window = native_window(rect=(1920, 0, 2240, 240))
        api = self.FakeApi([window])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.toml"
            state = root / ".codex-global-state.json"
            self.write_native_config(config)
            self.write_native_state(state, relative_anchor=(145, 8))
            controller = CodexNativeOverlayController(
                api,
                clock=lambda: now[0],
                config_path=config,
                global_state_path=state,
            )

            selected, reason = controller.poll(self.muse, self.monitors)
            self.assertEqual(selected, window)
            self.assertEqual(reason, "relocating")
            self.assertEqual(api.moves, [(window.hwnd, 1867, 5)])

            now[0] = 10.5
            selected, reason = controller.poll(self.muse, self.monitors)
            self.assertEqual(selected, window)
            self.assertEqual(reason, "relocating")
            self.assertEqual(api.moves, [(window.hwnd, 1867, 5)])
            diagnostic = controller.diagnostic_payload()
            self.assertEqual(diagnostic["pet_size_px"], 136)
            self.assertEqual(diagnostic["current_anchor"], {"x": 145, "y": 8})
            self.assertEqual(diagnostic["target_anchor"], {"x": 92, "y": 13})
            self.assertEqual(diagnostic["layout_profile"], "raised_for_activity_tray")
            self.assertEqual(diagnostic["vertical_raise_px"], 26)
            self.assertTrue(diagnostic["centering_attempted"])
            self.assertFalse(diagnostic["centering_complete"])
            self.assertFalse(diagnostic["centering_timeout"])

    def test_centering_completes_from_persisted_state_without_a_second_nudge(self) -> None:
        now = [20.0]
        window = native_window(rect=(1920, 0, 2240, 240))
        api = self.FakeApi([window])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.toml"
            state = root / ".codex-global-state.json"
            self.write_native_config(config)
            self.write_native_state(state, relative_anchor=(145, 8))
            controller = CodexNativeOverlayController(
                api,
                clock=lambda: now[0],
                config_path=config,
                global_state_path=state,
            )
            self.assertEqual(
                controller.poll(self.muse, self.monitors)[1],
                "relocating",
            )

            self.write_native_state(state, relative_anchor=(92, 13))
            now[0] = 20.5
            selected, reason = controller.poll(self.muse, self.monitors)

            self.assertEqual(selected, window)
            self.assertIsNone(reason)
            self.assertEqual(api.moves, [(window.hwnd, 1867, 5)])
            diagnostic = controller.diagnostic_payload()
            self.assertEqual(diagnostic["current_anchor"], {"x": 92, "y": 13})
            self.assertTrue(diagnostic["centering_attempted"])
            self.assertTrue(diagnostic["centering_complete"])
            self.assertFalse(diagnostic["centering_timeout"])
            self.assertIsNone(diagnostic["centering_diagnostic"])

    def test_centering_timeout_falls_back_ready_without_repeating_nudge(self) -> None:
        now = [30.0]
        window = native_window(rect=(1920, 0, 2240, 240))
        api = self.FakeApi([window])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.toml"
            state = root / ".codex-global-state.json"
            self.write_native_config(config)
            self.write_native_state(state, relative_anchor=(145, 8))
            controller = CodexNativeOverlayController(
                api,
                clock=lambda: now[0],
                config_path=config,
                global_state_path=state,
            )
            self.assertEqual(
                controller.poll(self.muse, self.monitors)[1],
                "relocating",
            )

            now[0] = 40.0
            selected, reason = controller.poll(self.muse, self.monitors)
            self.assertEqual(selected, window)
            self.assertIsNone(reason)
            self.assertEqual(api.moves, [(window.hwnd, 1867, 5)])
            diagnostic = controller.diagnostic_payload()
            self.assertTrue(diagnostic["centering_attempted"])
            self.assertFalse(diagnostic["centering_complete"])
            self.assertTrue(diagnostic["centering_timeout"])
            self.assertIsNotNone(diagnostic["centering_diagnostic"])

            now[0] = 50.0
            self.assertIsNone(controller.poll(self.muse, self.monitors)[1])
            self.assertEqual(api.moves, [(window.hwnd, 1867, 5)])

    def test_hidden_overlay_never_starts_native_centering(self) -> None:
        api = self.FakeApi([native_window(visible=False)])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.toml"
            state = root / ".codex-global-state.json"
            self.write_native_config(config)
            self.write_native_state(state, relative_anchor=(145, 8))
            controller = CodexNativeOverlayController(
                api,
                config_path=config,
                global_state_path=state,
            )

            window, reason = controller.poll(self.muse, self.monitors)

            self.assertIsNotNone(window)
            self.assertEqual(reason, "pet_hidden")
            self.assertEqual(api.moves, [])
            self.assertFalse(controller.diagnostic_payload()["centering_attempted"])

    def test_already_centered_state_is_ready_and_idempotent_after_restart(self) -> None:
        window = native_window(rect=(1920, 0, 2240, 240))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.toml"
            state = root / ".codex-global-state.json"
            self.write_native_config(config)
            self.write_native_state(state, relative_anchor=(92, 13))

            for _restart in range(2):
                api = self.FakeApi([window])
                controller = CodexNativeOverlayController(
                    api,
                    config_path=config,
                    global_state_path=state,
                )
                selected, reason = controller.poll(self.muse, self.monitors)

                self.assertEqual(selected, window)
                self.assertIsNone(reason)
                self.assertEqual(api.moves, [])
                diagnostic = controller.diagnostic_payload()
                self.assertEqual(diagnostic["pet_size_px"], 136)
                self.assertEqual(diagnostic["current_anchor"], {"x": 92, "y": 13})
                self.assertEqual(diagnostic["target_anchor"], {"x": 92, "y": 13})
                self.assertFalse(diagnostic["centering_attempted"])
                self.assertTrue(diagnostic["centering_complete"])
                self.assertFalse(diagnostic["centering_timeout"])

    def test_tucked_overlay_is_reported_and_never_moved(self) -> None:
        api = self.FakeApi([native_window(visible=False)])
        controller = CodexNativeOverlayController(api)

        window, reason = controller.poll(self.muse, self.monitors)

        self.assertIsNotNone(window)
        self.assertEqual(reason, "pet_hidden")
        self.assertEqual(api.moves, [])

    def test_missing_overlay_while_chatgpt_runs_is_reported_as_tucked(self) -> None:
        api = self.FakeApi([], running=True)

        window, reason = CodexNativeOverlayController(api).poll(
            self.muse,
            self.monitors,
        )

        self.assertIsNone(window)
        self.assertEqual(reason, "pet_hidden")
        self.assertEqual(api.moves, [])

    def test_missing_overlay_and_process_is_reported_as_codex_stopped(self) -> None:
        api = self.FakeApi([], running=False)

        window, reason = CodexNativeOverlayController(api).poll(
            self.muse,
            self.monitors,
        )

        self.assertIsNone(window)
        self.assertEqual(reason, "codex_not_running")
        self.assertEqual(api.moves, [])

    def test_visible_overlay_already_contained_is_ready_without_move(self) -> None:
        window = native_window(rect=(1920, 0, 2240, 240))
        api = self.FakeApi([window])

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.toml"
            state = root / ".codex-global-state.json"
            self.write_native_config(config)
            self.write_native_state(state, relative_anchor=(92, 13))
            selected, reason = CodexNativeOverlayController(
                api,
                config_path=config,
                global_state_path=state,
            ).poll(self.muse, self.monitors)

        self.assertEqual(selected, window)
        self.assertIsNone(reason)
        self.assertEqual(api.moves, [])
        self.assertTrue(rect_is_contained_by_monitor(window.rect, self.muse))

    def test_primary_overlay_moves_outward_without_overlapping_primary(self) -> None:
        window = native_window(rect=(400, 300, 913, 800))
        api = self.FakeApi([window])
        controller = CodexNativeOverlayController(api)

        selected, reason = controller.poll(self.muse, self.monitors)

        self.assertEqual(selected, window)
        self.assertEqual(reason, "relocating")
        self.assertEqual(api.moves, [(window.hwnd, 1920, 0)])

    def test_move_is_not_ready_until_codex_reflows_inside_muse(self) -> None:
        initial = native_window(hwnd=100, rect=(400, 300, 913, 800))
        api = self.FakeApi([initial])

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.toml"
            state = root / ".codex-global-state.json"
            self.write_native_config(config)
            self.write_native_state(state, relative_anchor=(92, 13))
            controller = CodexNativeOverlayController(
                api,
                config_path=config,
                global_state_path=state,
            )
            self.assertEqual(controller.poll(self.muse, self.monitors)[1], "relocating")

            api.windows = [native_window(hwnd=100, rect=(1920, 0, 2240, 240))]
            selected, reason = controller.poll(self.muse, self.monitors)

            self.assertEqual(selected.hwnd, 100)
            self.assertIsNone(reason)
            self.assertEqual(len(api.moves), 1)
            self.assertTrue(controller.diagnostic_payload()["move_succeeded"])
            self.assertTrue(controller.diagnostic_payload()["reflow_observed"])
            self.assertFalse(controller.diagnostic_payload()["reflow_timeout"])

    def test_stable_oversized_overlay_reports_native_reflow_timeout(self) -> None:
        now = [10.0]
        oversized = native_window(hwnd=100, rect=(400, 300, 913, 800))
        api = self.FakeApi([oversized])
        controller = CodexNativeOverlayController(api, clock=lambda: now[0])

        self.assertEqual(controller.poll(self.muse, self.monitors)[1], "relocating")
        now[0] = 13.1
        self.assertEqual(controller.poll(self.muse, self.monitors)[1], "relocating")
        diagnostic = controller.diagnostic_payload()

        self.assertTrue(diagnostic["move_succeeded"])
        self.assertFalse(diagnostic["reflow_observed"])
        self.assertTrue(diagnostic["reflow_timeout"])
        self.assertIn("legacy pet layout", diagnostic["diagnostic"])

    def test_active_reflow_progress_postpones_timeout(self) -> None:
        now = [20.0]
        initial = native_window(hwnd=100, rect=(400, 300, 913, 800))
        api = self.FakeApi([initial])
        controller = CodexNativeOverlayController(api, clock=lambda: now[0])
        controller.poll(self.muse, self.monitors)

        now[0] = 22.9
        api.windows = [native_window(hwnd=100, rect=(1920, 0, 2370, 400))]
        controller.poll(self.muse, self.monitors)
        now[0] = 23.1
        controller.poll(self.muse, self.monitors)
        diagnostic = controller.diagnostic_payload()

        self.assertTrue(diagnostic["reflow_observed"])
        self.assertFalse(diagnostic["reflow_timeout"])
        self.assertIsNone(diagnostic["diagnostic"])

    def test_reacquires_recreated_overlay(self) -> None:
        api = self.FakeApi([native_window(hwnd=100, rect=(1920, 0, 2240, 240))])
        controller = CodexNativeOverlayController(api)
        self.assertEqual(controller.poll(self.muse, self.monitors)[0].hwnd, 100)

        api.windows = [native_window(hwnd=200, rect=(500, 200, 1013, 700))]
        selected, reason = controller.poll(self.muse, self.monitors)

        self.assertEqual(selected.hwnd, 200)
        self.assertEqual(reason, "relocating")
        self.assertEqual(api.moves[-1][0], 200)

    def test_negative_monitor_coordinates_are_supported(self) -> None:
        muse = Monitor(1, r"\\.\DISPLAY2", -320, 0, 320, 240, False)
        position = choose_native_overlay_position(
            (100, 100, 613, 600),
            muse,
            [self.primary, muse],
        )

        self.assertEqual(position, (-513, 0))

    def test_ambiguous_visible_overlays_are_not_moved(self) -> None:
        api = self.FakeApi([native_window(hwnd=100), native_window(hwnd=200)])
        selected, reason = CodexNativeOverlayController(api).poll(
            self.muse,
            self.monitors,
        )

        self.assertIsNone(selected)
        self.assertEqual(reason, "relocating")
        self.assertEqual(api.moves, [])

    def test_cached_overlay_does_not_bypass_visible_ambiguity(self) -> None:
        first = native_window(hwnd=100)
        second = native_window(hwnd=200)
        api = self.FakeApi([first])
        controller = CodexNativeOverlayController(api)
        controller.locate()
        api.windows = [first, second]

        selected, reason = controller.poll(self.muse, self.monitors)

        self.assertIsNone(selected)
        self.assertEqual(reason, "relocating")
        self.assertEqual(api.moves, [])


class CodexSessionStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.session = self.root / "session.jsonl"
        self.tracker = CodexSessionState(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def append(self, record: dict) -> str:
        with self.session.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")
        self.tracker.next_scan_at = 0
        return self.tracker.poll()

    def test_tracks_work_completion_and_errors(self) -> None:
        self.assertEqual(
            self.append({"type": "event_msg", "payload": {"type": "user_message"}}),
            "running",
        )
        self.assertEqual(
            self.append(
                {
                    "type": "response_item",
                    "payload": {"type": "message", "role": "assistant", "phase": "final"},
                }
            ),
            "waving",
        )
        self.assertEqual(
            self.append({"type": "event_msg", "payload": {"type": "turn_aborted"}}),
            "failed",
        )

    def test_request_user_input_waits(self) -> None:
        state = self.append(
            {
                "type": "response_item",
                "payload": {"type": "custom_tool_call", "name": "request_user_input"},
            }
        )
        self.assertEqual(state, "waiting")

    def test_tracks_last_visible_assistant_text(self) -> None:
        self.append(
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "phase": "commentary",
                    "content": [{"type": "output_text", "text": "Micro gauche et droit actifs."}],
                },
            }
        )
        self.assertEqual(self.tracker.last_assistant_text, "Micro gauche et droit actifs.")

    def test_excludes_non_visible_assistant_content(self) -> None:
        payload = {
            "type": "message",
            "role": "assistant",
            "content": [
                {"type": "reasoning", "text": "private"},
                {"type": "output_text", "text": "visible"},
            ],
        }
        self.assertEqual(visible_assistant_text(payload), "visible")


class CodexRealtimeStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.log = self.root / f"codex-desktop-test-{os.getpid()}-t0-i1-120000-0.log"
        self.tracker = CodexRealtimeState(self.root)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def append(self, text: str) -> bool:
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write(text + "\n")
        self.tracker.next_scan_at = 0.0
        return self.tracker.poll()

    def test_follows_successful_realtime_start_and_stop(self) -> None:
        self.assertTrue(
            self.append(
                "info [AppServerConnection] response_routed errorCode=null "
                "method=thread/realtime/start"
            )
        )
        self.assertTrue(self.tracker.confirmed)
        self.assertFalse(
            self.append(
                "info [AppServerConnection] response_routed errorCode=null "
                "method=thread/realtime/stop"
            )
        )

    def test_ignores_failed_start_and_unrelated_voice_methods(self) -> None:
        self.assertFalse(
            self.append(
                "info [AppServerConnection] response_routed errorCode=denied "
                "method=thread/realtime/start"
            )
        )
        self.assertFalse(
            self.append(
                "info [AppServerConnection] response_routed errorCode=null "
                "method=thread/realtime/listVoices"
            )
        )

    def test_voice_button_shows_provisional_orb_immediately(self) -> None:
        self.tracker.note_action(CODEX_ACTIONS[VK_F13 + 5], now=10.0)
        self.assertTrue(self.tracker.poll(now=10.0))
        self.assertFalse(self.tracker.poll(now=14.1))

    def test_initial_tail_recovers_current_realtime_state(self) -> None:
        self.log.write_text(
            "info [AppServerConnection] realtime_session_started session=rtc_test\n",
            encoding="utf-8",
        )
        self.assertTrue(self.tracker.poll())

    def test_restart_recovers_start_older_than_previous_tail_limit(self) -> None:
        self.log.write_text(
            "info [AppServerConnection] realtime_session_started session=rtc_test\n"
            + ("unrelated desktop log line\n" * 25000),
            encoding="utf-8",
        )
        self.assertGreater(self.log.stat().st_size, 512 * 1024)
        self.assertTrue(self.tracker.poll())

    def test_restart_recovers_start_from_previous_log_rotation(self) -> None:
        self.log.write_text(
            "info [AppServerConnection] realtime_session_started session=rtc_test\n",
            encoding="utf-8",
        )
        current = self.root / self.log.name.replace("-0.log", "-1.log")
        current.write_text("info [AppServerConnection] heartbeat\n", encoding="utf-8")
        os.utime(self.log, (1, 1))
        os.utime(current, (2, 2))

        self.assertTrue(self.tracker.poll())
        self.assertEqual(self.tracker.path, current)

    def test_summary_text_cannot_trigger_realtime_state(self) -> None:
        self.assertFalse(
            self.append(
                "info [diagnostics] previous marker was realtime_session_started"
            )
        )

    def test_dead_codex_process_restores_pet_without_stop_event(self) -> None:
        self.log.write_text(
            "info [AppServerConnection] realtime_session_started session=rtc_test\n",
            encoding="utf-8",
        )
        with patch.object(CodexRealtimeState, "_process_is_running", return_value=False):
            self.assertFalse(self.tracker.poll())


class RealtimeOrbTests(unittest.TestCase):
    def test_orb_is_muse_sized_colored_and_animated(self) -> None:
        first = render_realtime_orb(0.0)
        second = render_realtime_orb(0.1)

        self.assertEqual(first.size, (320, 240))
        self.assertEqual(first.getpixel((0, 0))[:3], (13, 17, 23))
        center = first.getpixel((160, 120))
        self.assertGreater(center[2], 220)
        self.assertNotEqual(first.tobytes(), second.tobytes())
        perceptual_delta = sum(ImageStat.Stat(ImageChops.difference(first, second)).mean[:3])
        self.assertGreater(perceptual_delta, 4.0)


class PetAnimationSchedulingTests(unittest.TestCase):
    class FakeRoot:
        def __init__(self) -> None:
            self.next_id = 0
            self.scheduled: list[tuple[str, int]] = []
            self.cancelled: list[str] = []

        def after(self, delay: int, _callback: object) -> str:
            timer = f"after#{self.next_id}"
            self.next_id += 1
            self.scheduled.append((timer, delay))
            return timer

        def after_cancel(self, timer: str) -> None:
            self.cancelled.append(timer)

    def test_same_state_hardware_action_forces_immediate_frame(self) -> None:
        window = object.__new__(PetWindow)
        window.root = self.FakeRoot()
        window.state = "running"
        window.frame_index = 4
        window.manual_until = 0.0
        window.animation_timer = "after#old"

        window.set_state("running", manual=True)

        self.assertEqual(window.frame_index, 0)
        self.assertEqual(window.root.cancelled, ["after#old"])
        self.assertEqual(window.root.scheduled[-1][1], 0)


class CodexActionTests(unittest.TestCase):
    class FakeRoot:
        def __init__(self) -> None:
            self.scheduled: list[tuple[int, object]] = []

        def after(self, delay: int, callback: object) -> None:
            self.scheduled.append((delay, callback))

    def test_all_muse_hotkeys_have_unique_codex_actions(self) -> None:
        self.assertEqual(list(CODEX_ACTIONS), list(range(VK_F13, VK_F13 + 8)))
        self.assertEqual(len({action.name for action in CODEX_ACTIONS.values()}), 8)

    def test_codex_shortcut_mapping(self) -> None:
        shortcuts = {
            action.name: (action.key, action.modifiers) for action in CODEX_ACTIONS.values()
        }
        self.assertEqual(shortcuts["Dictation"], (ord("D"), (VK_CONTROL, VK_SHIFT)))
        self.assertEqual(shortcuts["Quick chat"], (ord("N"), (VK_CONTROL, VK_MENU)))
        self.assertEqual(shortcuts["Previous chat"], (VK_OEM_4, (VK_CONTROL, VK_SHIFT)))
        self.assertEqual(shortcuts["Next chat"], (VK_OEM_6, (VK_CONTROL, VK_SHIFT)))

    def test_dictation_ptt_holds_and_releases_the_native_shortcut(self) -> None:
        action = CODEX_ACTIONS[VK_F13]

        self.assertEqual(
            shortcut_key_events(action, True),
            ((VK_CONTROL, False), (VK_SHIFT, False), (ord("D"), False)),
        )
        self.assertEqual(
            shortcut_key_events(action, False),
            ((ord("D"), True), (VK_SHIFT, True), (VK_CONTROL, True)),
        )

    def test_dictation_lifecycle_wraps_successful_ptt_down_and_up(self) -> None:
        hotkeys = WindowsCodexHotkeys()
        hotkeys.root = self.FakeRoot()
        events: list[tuple[str, bool]] = []
        hotkeys.set_dictation_state_callback(
            lambda active: events.append(("media", active))
        )
        action = CODEX_ACTIONS[VK_F13]

        class FakeUser32:
            @staticmethod
            def GetAsyncKeyState(_key: int) -> int:
                return 0

        class FakeWindll:
            user32 = FakeUser32()

        def send_shortcut_state(_action: object, down: bool) -> bool:
            events.append(("shortcut", down))
            return True

        with (
            patch.object(hotkeys, "send_shortcut_state", side_effect=send_shortcut_state),
            patch("codex_muse.ctypes.windll", FakeWindll()),
        ):
            hotkeys.start_dictation_ptt(VK_F13, action)
            hotkeys.release_dictation_after_trigger(VK_F13, action)

        self.assertEqual(
            events,
            [
                ("shortcut", True),
                ("media", True),
                ("shortcut", False),
                ("media", False),
            ],
        )
        self.assertFalse(hotkeys.dictation_shortcut_down)

    def test_failed_ptt_key_down_does_not_start_media_lifecycle(self) -> None:
        hotkeys = WindowsCodexHotkeys()
        hotkeys.root = self.FakeRoot()
        states: list[bool] = []
        hotkeys.set_dictation_state_callback(states.append)

        with patch.object(hotkeys, "send_shortcut_state", return_value=False):
            hotkeys.start_dictation_ptt(VK_F13, CODEX_ACTIONS[VK_F13])

        self.assertEqual(states, [])
        self.assertFalse(hotkeys.dictation_shortcut_down)

    def test_voice_lifecycle_starts_only_after_shortcut_was_sent(self) -> None:
        hotkeys = WindowsCodexHotkeys()
        actions: list[object] = []
        hotkeys.set_action_sent_callback(actions.append)
        voice = CODEX_ACTIONS[VK_F13 + 5]

        with patch.object(hotkeys, "send_shortcut", return_value=False):
            self.assertFalse(hotkeys.send_action_shortcut(voice))
        self.assertEqual(actions, [])

        with patch.object(hotkeys, "send_shortcut", return_value=True):
            self.assertTrue(hotkeys.send_action_shortcut(voice))
        self.assertEqual(actions, [voice])


class HotkeyRetryTests(unittest.TestCase):
    class FakeHotkeys:
        def __init__(self) -> None:
            self.attempts = 0
            self.active = False
            self.close_count = 0
            self.poll_count = 0

        def begin_start(self, _root: object, _callback: object) -> None:
            self.attempts += 1

        def complete_start(self) -> bool:
            if self.attempts == 1:
                raise OSError("F13 is already registered")
            self.active = True
            return True

        def is_running(self) -> bool:
            return self.active

        def poll(self) -> None:
            self.poll_count += 1

        def close(self) -> None:
            self.close_count += 1
            self.active = False

    def test_registration_failure_is_nonfatal_and_retried(self) -> None:
        hotkeys = self.FakeHotkeys()
        controller = HotkeyRetryController(hotkeys, retry_seconds=5.0)

        self.assertFalse(controller.poll(object(), object(), now=0.0))
        self.assertFalse(controller.poll(object(), object(), now=0.1))
        self.assertEqual(hotkeys.attempts, 1)
        self.assertEqual(hotkeys.close_count, 1)

        self.assertFalse(controller.poll(object(), object(), now=5.0))
        self.assertEqual(hotkeys.attempts, 1)
        self.assertFalse(controller.poll(object(), object(), now=5.1))
        self.assertEqual(hotkeys.attempts, 2)

        self.assertTrue(controller.poll(object(), object(), now=5.2))
        self.assertTrue(controller.ready)
        self.assertEqual(hotkeys.poll_count, 1)


class NativeMuseRuntimeTests(unittest.TestCase):
    class FakeRoot:
        def __init__(self) -> None:
            self.mapped = False
            self.destroyed = False
            self.width = 1
            self.height = 1
            self.x = 0
            self.y = 0
            self.attributes_seen: list[tuple[object, ...]] = []
            self.configuration: dict[str, object] = {}
            self.scheduled: list[tuple[int, object]] = []

        def withdraw(self) -> None:
            self.mapped = False

        def title(self, _title: str) -> None:
            pass

        def configure(self, **values: object) -> None:
            self.configuration.update(values)

        def resizable(self, *_values: object) -> None:
            pass

        def minsize(self, *_values: object) -> None:
            pass

        def maxsize(self, *_values: object) -> None:
            pass

        def overrideredirect(self, _enabled: bool) -> None:
            pass

        def attributes(self, *values: object) -> None:
            self.attributes_seen.append(values)

        def bind(self, *_values: object) -> None:
            pass

        def protocol(self, *_values: object) -> None:
            pass

        def geometry(self, geometry: str) -> None:
            match = __import__("re").fullmatch(
                r"(\d+)x(\d+)([+-]\d+)([+-]\d+)",
                geometry,
            )
            if match:
                self.width, self.height, self.x, self.y = map(int, match.groups())

        def deiconify(self) -> None:
            self.mapped = True

        def lift(self) -> None:
            pass

        def after(self, delay: int, callback: object) -> str:
            self.scheduled.append((delay, callback))
            return f"after#{len(self.scheduled)}"

        def winfo_ismapped(self) -> bool:
            return self.mapped

        def winfo_width(self) -> int:
            return self.width

        def winfo_height(self) -> int:
            return self.height

        def winfo_x(self) -> int:
            return self.x

        def winfo_y(self) -> int:
            return self.y

        def destroy(self) -> None:
            self.destroyed = True

        def mainloop(self) -> None:
            pass

    class FakeHotkeys:
        def close(self) -> None:
            pass

    class FakeBackgroundWindowApi:
        def __init__(self) -> None:
            self.stabilize_calls = 0
            self.disable_calls = 0
            self.show_calls = 0
            self.raise_calls = 0
            self.place_calls: list[int] = []

        def stabilize(self, _root: object) -> bool:
            self.stabilize_calls += 1
            return True

        def disable_activation(self, _root: object) -> bool:
            self.disable_calls += 1
            return True

        def show_without_activation(
            self,
            root: object,
            _x: int,
            _y: int,
            _width: int,
            _height: int,
        ) -> bool:
            self.show_calls += 1
            self.disable_activation(root)
            root.deiconify()
            return True

        def raise_without_activation(self, _root: object) -> bool:
            self.raise_calls += 1
            return True

        def place_behind(self, _root: object, window: NativeWindowInfo) -> bool:
            self.place_calls.append(window.hwnd)
            return True

    class FakeOverlayController:
        def __init__(self, result: tuple[NativeWindowInfo | None, str | None]):
            self.result = result
            self.calls = 0

        def poll(
            self,
            _monitor: Monitor,
            _monitors: list[Monitor],
        ) -> tuple[NativeWindowInfo | None, str | None]:
            self.calls += 1
            return self.result

        @staticmethod
        def diagnostic_payload() -> dict[str, object]:
            return {
                "move_succeeded": True,
                "reflow_observed": True,
                "reflow_timeout": False,
                "diagnostic": None,
            }

    def make_runtime(
        self,
        status_path: Path,
        controller: object | None = None,
        background_window_api: object | None = None,
    ) -> NativeMuseRuntime:
        monitor = Monitor(1, r"\\.\DISPLAY2", 1920, 0, 320, 240, False)
        return NativeMuseRuntime(
            monitor,
            None,
            self.FakeHotkeys(),
            BridgeStatus(status_path, "native"),
            controller or self.FakeOverlayController((None, "codex_not_running")),
            self.FakeRoot(),
            background_window_api,
        )

    def test_native_background_is_black_and_never_topmost(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            runtime = self.make_runtime(Path(directory) / "status.json")

            self.assertTrue(runtime.root.mapped)
            self.assertEqual(runtime.root.configuration["background"], "#000000")
            self.assertIn(("-topmost", False), runtime.root.attributes_seen)
            self.assertFalse(hasattr(runtime, "label"))
            self.assertFalse(hasattr(runtime, "animation_timer"))

    def test_native_background_is_mapped_and_raised_without_activation(self) -> None:
        background_api = self.FakeBackgroundWindowApi()
        with tempfile.TemporaryDirectory() as directory:
            runtime = self.make_runtime(
                Path(directory) / "status.json",
                background_window_api=background_api,
            )

            self.assertTrue(runtime.root.mapped)
            self.assertEqual(background_api.stabilize_calls, 1)
            self.assertEqual(background_api.show_calls, 1)
            self.assertGreaterEqual(background_api.disable_calls, 1)
            self.assertEqual(background_api.raise_calls, 1)

    def test_ready_status_requires_visible_contained_native_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            status_path = Path(directory) / "status.json"
            runtime = self.make_runtime(status_path)
            runtime.native_window = native_window(rect=(1920, 0, 2240, 240))
            runtime.waiting_reason = None

            runtime.publish_status(force=True)
            payload = json.loads(status_path.read_text(encoding="utf-8"))

            self.assertEqual(payload["state"], "ready")
            self.assertEqual(payload["display_mode"], "native")
            self.assertTrue(payload["output_ready"])
            self.assertTrue(payload["native_overlay"]["on_muse"])
            self.assertTrue(payload["native_overlay"]["move_succeeded"])
            self.assertTrue(payload["native_overlay"]["reflow_observed"])
            self.assertFalse(payload["native_overlay"]["reflow_timeout"])
            self.assertEqual(payload["frame_count"], 0)

    def test_ready_status_requires_background_at_muse_coordinates(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            status_path = Path(directory) / "status.json"
            runtime = self.make_runtime(status_path)
            runtime.native_window = native_window(rect=(1920, 0, 2240, 240))
            runtime.waiting_reason = None
            runtime.root.x = 0

            runtime.publish_status(force=True)
            payload = json.loads(status_path.read_text(encoding="utf-8"))

            self.assertEqual(payload["state"], "waiting")
            self.assertEqual(payload["waiting_reason"], "relocating")
            self.assertFalse(payload["output_ready"])

    def test_tucked_pet_waits_without_local_fallback(self) -> None:
        hidden = native_window(visible=False)
        controller = self.FakeOverlayController((hidden, "pet_hidden"))
        with tempfile.TemporaryDirectory() as directory:
            status_path = Path(directory) / "status.json"
            runtime = self.make_runtime(status_path, controller)

            runtime.poll_native_overlay([runtime.monitor])
            runtime.publish_status(force=True)
            payload = json.loads(status_path.read_text(encoding="utf-8"))

            self.assertEqual(payload["state"], "waiting")
            self.assertEqual(payload["waiting_reason"], "pet_hidden")
            self.assertIn("Wake Pet", payload["message"])
            self.assertFalse(payload["output_ready"])
            self.assertEqual(controller.calls, 1)

    def test_visible_non_topmost_pet_keeps_background_behind_it(self) -> None:
        background_api = self.FakeBackgroundWindowApi()
        visible = native_window(rect=(1920, 0, 2240, 240), ex_style=0)
        controller = self.FakeOverlayController((visible, None))
        with tempfile.TemporaryDirectory() as directory:
            runtime = self.make_runtime(
                Path(directory) / "status.json",
                controller,
                background_api,
            )

            runtime.poll_native_overlay([runtime.monitor])

            self.assertEqual(background_api.place_calls, [visible.hwnd])

    def test_monitor_disconnect_releases_without_moving_overlay(self) -> None:
        controller = self.FakeOverlayController(
            (native_window(rect=(1920, 0, 2240, 240)), None)
        )
        with tempfile.TemporaryDirectory() as directory:
            runtime = self.make_runtime(Path(directory) / "status.json", controller)

            runtime.detach_monitor()

            self.assertFalse(runtime.display_connected)
            self.assertFalse(runtime.root.mapped)
            self.assertEqual(runtime.waiting_reason, "muse_missing")
            self.assertEqual(controller.calls, 0)

    def test_hardware_action_reasserts_overlay_without_local_animation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            runtime = self.make_runtime(Path(directory) / "status.json")
            initial_count = len(runtime.root.scheduled)

            runtime.handle_action(CODEX_ACTIONS[VK_F13])

            new_delays = [delay for delay, _callback in runtime.root.scheduled[initial_count:]]
            self.assertEqual(new_delays, [50, 250])
            self.assertFalse(hasattr(runtime, "state"))


class BridgeHealthTests(unittest.TestCase):
    class FakeRoot:
        def __init__(self) -> None:
            self.mapped = False
            self.scheduled: list[tuple[int, object]] = []

        def winfo_ismapped(self) -> bool:
            return self.mapped

        def geometry(self, _geometry: str) -> None:
            pass

        def deiconify(self) -> None:
            self.mapped = True

        def withdraw(self) -> None:
            self.mapped = False

        def overrideredirect(self, _enabled: bool) -> None:
            pass

        def attributes(self, *_args: object) -> None:
            pass

        def lift(self) -> None:
            pass

        def after(self, delay: int, callback: object) -> None:
            self.scheduled.append((delay, callback))

    @staticmethod
    def fake_window(status: BridgeStatus) -> PetWindow:
        window = object.__new__(PetWindow)
        window.root = BridgeHealthTests.FakeRoot()
        window.status = status
        window.monitor = None
        window.display_connected = False
        window.preview = False
        window.preferred_monitor_name = None
        window.frame_count = 0
        window.last_frame_at = None
        window.last_status_write_at = 0.0
        return window

    def test_status_is_atomic_and_matches_launcher_schema(self) -> None:
        monitor = Monitor(2, r"\\.\DISPLAY3", 1920, 0, 320, 240, False)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "bridge-status.json"
            status = BridgeStatus(path, "independent")

            self.assertTrue(status.publish("ready", monitor, True, 7, 123.5))
            payload = json.loads(path.read_text(encoding="utf-8"))

            self.assertEqual(payload["pid"], os.getpid())
            self.assertEqual(payload["schema_version"], 2)
            self.assertEqual(payload["display_mode"], "independent")
            self.assertEqual(payload["state"], "ready")
            self.assertEqual(payload["monitor"]["name"], r"\\.\DISPLAY3")
            self.assertEqual(payload["monitor"]["width"], 320)
            self.assertTrue(payload["window_mapped"])
            self.assertEqual(payload["frame_count"], 7)
            self.assertEqual(payload["last_frame_at"], 123.5)
            self.assertIsNone(payload["message"])
            self.assertTrue(payload["updated_at"].endswith("Z"))
            self.assertEqual(list(root.glob("*.tmp")), [])

            self.assertTrue(status.publish_error("renderer failed"))
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["state"], "error")
            self.assertEqual(payload["message"], "renderer failed")

    def test_status_retries_a_transient_windows_reader_lock(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bridge-status.json"
            status = BridgeStatus(path, "independent")
            real_replace = os.replace
            attempts = 0

            def replace_after_one_lock(source: Path, destination: Path) -> None:
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    raise PermissionError("status reader still has the old file open")
                real_replace(source, destination)

            with patch("codex_muse.os.replace", side_effect=replace_after_one_lock):
                self.assertTrue(status.publish("waiting", None, False, 0))

            self.assertEqual(attempts, 2)
            self.assertTrue(path.is_file())
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_status_reports_reduced_motion_preference(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bridge-status.json"
            with patch("codex_muse.windows_animations_enabled", return_value=False):
                status = BridgeStatus(path, "native")
                status.publish(
                    "waiting",
                    None,
                    False,
                    0,
                    waiting_reason="muse_missing",
                )

            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertFalse(payload["animations_enabled"])

    def test_window_status_tracks_heartbeat_render_attach_and_detach(self) -> None:
        monitor = Monitor(2, r"\\.\DISPLAY3", 1920, 0, 320, 240, False)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bridge-status.json"
            window = self.fake_window(BridgeStatus(path, "independent"))

            window.heartbeat()
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["state"], "waiting")
            self.assertEqual(len(window.root.scheduled), 1)

            window.record_frame()
            window.attach_monitor(monitor, announce=False)
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["state"], "ready")
            self.assertTrue(payload["window_mapped"])
            self.assertEqual(payload["frame_count"], 1)

            window.detach_monitor()
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["state"], "waiting")
            self.assertIsNone(payload["monitor"])
            self.assertFalse(payload["window_mapped"])

    def test_mutex_name_is_scoped_by_checkout_and_session(self) -> None:
        first = bridge_mutex_name(Path("checkout-a/codex_muse.py"), 1)

        self.assertTrue(first.startswith("Local\\ChatGPETMuse-1-"))
        self.assertEqual(first, bridge_mutex_name(Path("checkout-a/codex_muse.py"), 1))
        self.assertNotEqual(first, bridge_mutex_name(Path("checkout-b/codex_muse.py"), 1))
        self.assertNotEqual(first, bridge_mutex_name(Path("checkout-a/codex_muse.py"), 2))

    @unittest.skipUnless(os.name == "nt", "Windows named mutex test")
    def test_mutex_rejects_a_duplicate_and_releases_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "codex_muse.py"
            first = BridgeInstanceMutex(script, session_id=77)
            second = BridgeInstanceMutex(script, session_id=77)
            third = BridgeInstanceMutex(script, session_id=77)
            first.acquire()
            try:
                with self.assertRaisesRegex(RuntimeError, "already running"):
                    second.acquire()
            finally:
                first.close()

            third.acquire()
            third.close()


class PetFrameTests(unittest.TestCase):
    def test_renders_long_session_text_inside_muse_bubble(self) -> None:
        bubble = render_text_bubble("mot-sans-espace-" * 80)

        self.assertIsNotNone(bubble)
        self.assertEqual(bubble.size, (304, 60))
        self.assertLess(min(bubble.convert("L").getextrema()), 100)

    def test_finds_saturated_blue_mascot_pixels(self) -> None:
        image = Image.new("RGB", (20, 20), "white")
        image.paste((65, 105, 220), (4, 6, 15, 18))
        self.assertEqual(pet_blue_bbox(image), (4, 6, 15, 18))

    def test_ignores_thin_blue_text_around_mascot(self) -> None:
        image = Image.new("RGB", (80, 60), "white")
        image.paste((65, 105, 220), (20, 15, 55, 50))
        ImageDraw.Draw(image).line((2, 5, 75, 5), fill=(30, 90, 210), width=1)

        self.assertEqual(
            pet_blue_bbox(image, suppress_thin_noise=True),
            (20, 15, 55, 50),
        )

    def test_selects_largest_blue_mascot(self) -> None:
        image = Image.new("RGB", (120, 80), "white")
        image.paste((65, 105, 220), (10, 10, 30, 30))
        image.paste((65, 105, 220), (55, 15, 105, 70))

        self.assertEqual(
            pet_blue_bbox(image, suppress_thin_noise=True),
            (55, 15, 105, 70),
        )

    def test_finds_non_blue_pet_and_ignores_thin_colored_ui(self) -> None:
        image = Image.new("RGB", (120, 90), "white")
        draw = ImageDraw.Draw(image)
        draw.line((2, 5, 115, 5), fill=(30, 90, 210), width=1)
        draw.rectangle((25, 20, 55, 70), fill=(225, 95, 35))
        draw.rectangle((70, 25, 100, 72), fill=(130, 85, 175))

        self.assertEqual(
            pet_color_bbox(image, suppress_thin_noise=True),
            (25, 20, 101, 73),
        )

    def test_reads_selected_pet_from_codex_desktop_settings(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.toml"
            config.write_text(
                '[desktop]\nselected-avatar-id = "hoots"\n'
                'avatar-overlay-mascot-width-px = 180\n',
                encoding="utf-8",
            )

            self.assertEqual(read_codex_desktop_settings(config), ("hoots", 180))

    def test_switching_selected_pet_discards_the_previous_frame(self) -> None:
        codex = Image.new("RGBA", (192, 208), (60, 110, 220, 255))
        hoots = Image.new("RGBA", (192, 208), (225, 105, 25, 255))
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.toml"
            config.write_text(
                '[desktop]\nselected-avatar-id = "codex"\n',
                encoding="utf-8",
            )
            mirror = CodexOverlayMirror({"codex": codex, "hoots": hoots}, config)
            old_frame = mirror.last_frame
            config.write_text(
                '[desktop]\nselected-avatar-id = "hoots"\n',
                encoding="utf-8",
            )

            changed = mirror._refresh_selected_avatar(None, force=True)

            self.assertTrue(changed)
            self.assertEqual(mirror.active_avatar_id, "hoots")
            self.assertIs(mirror.sheet, hoots)
            self.assertIsNot(mirror.last_frame, old_frame)
            self.assertGreater(mirror.last_frame.getpixel((160, 120))[0], 200)

    def test_crops_activity_bubble_relative_to_overlay(self) -> None:
        image = Image.new("RGB", (760, 440), "white")
        capture_offset = (35, 315)
        bubble_rect = (31, 37, 637, 134)
        ImageDraw.Draw(image).rectangle(bubble_rect, fill=(245, 245, 245))
        ImageDraw.Draw(image).rectangle((100, 75, 300, 92), fill=(20, 20, 20))

        bubble = bubble_crop_for_overlay(image, capture_offset)

        self.assertIsNotNone(bubble)
        self.assertEqual(bubble.size, (606, 97))

    def test_ignores_empty_bubble_area(self) -> None:
        image = Image.new("RGB", (760, 440), "white")
        self.assertIsNone(bubble_crop_for_overlay(image, (35, 315)))

    def test_extracts_live_pet_and_removes_white_background(self) -> None:
        image = Image.new("RGB", (120, 120), "white")
        ImageDraw.Draw(image).rectangle((40, 30, 80, 95), fill=(70, 110, 225))

        pet = CodexOverlayMirror._extract_live_pet(image, (40, 30, 81, 96))

        self.assertEqual(pet.mode, "RGBA")
        self.assertEqual(pet.getpixel((0, 0))[3], 0)
        self.assertEqual(max(pet.getchannel("A").getextrema()), 255)


if __name__ == "__main__":
    unittest.main()
