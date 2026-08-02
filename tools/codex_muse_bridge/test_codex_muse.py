import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from codex_muse import (
    CODEX_ACTIONS,
    VK_CONTROL,
    VK_F13,
    VK_MENU,
    VK_OEM_4,
    VK_OEM_6,
    VK_SHIFT,
    CodexOverlayMirror,
    CodexPetSelection,
    CodexSessionState,
    Monitor,
    bubble_crop_for_overlay,
    choose_monitor,
    find_muse_monitor,
    parse_args,
    pet_blue_bbox,
    pet_color_bbox,
    read_codex_desktop_settings,
    render_text_bubble,
    shortcut_key_events,
    visible_assistant_text,
)


class BridgeModeTests(unittest.TestCase):
    def test_independent_rendering_is_the_default(self) -> None:
        self.assertFalse(parse_args([]).overlay_mirror)
        self.assertTrue(parse_args(["--overlay-mirror"]).overlay_mirror)
        self.assertFalse(parse_args(["--no-overlay-mirror"]).overlay_mirror)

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

    def test_explicit_missing_monitor_waits_for_reconnect(self) -> None:
        primary = Monitor(0, r"\\.\DISPLAY1", 0, 0, 1920, 1080, True)

        self.assertIsNone(choose_monitor([primary], requested=2, preview=False))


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


class CodexActionTests(unittest.TestCase):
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
