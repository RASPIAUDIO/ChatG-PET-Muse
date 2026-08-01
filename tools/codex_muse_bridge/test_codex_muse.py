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
    CodexSessionState,
    bubble_crop_for_overlay,
    pet_blue_bbox,
    render_text_bubble,
    shortcut_key_events,
    visible_assistant_text,
)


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
