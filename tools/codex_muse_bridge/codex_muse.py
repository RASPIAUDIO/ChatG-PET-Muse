#!/usr/bin/env python3
"""Display the locally installed Codex pet on the Muse Radio USB monitor."""

from __future__ import annotations

import argparse
import ctypes
import io
import json
import os
import queue
import re
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tkinter as tk
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageGrab, ImageStat, ImageTk

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 support for existing Windows installs.
    import tomli as tomllib


SPRITE_COLUMNS = 8
MIN_SPRITE_ROWS = 9
SPRITE_WIDTH = 192
SPRITE_HEIGHT = 208

ANIMATIONS: dict[str, list[tuple[int, int, int]]] = {
    "idle": [
        (0, 0, 1680),
        (0, 1, 660),
        (0, 2, 660),
        (0, 3, 840),
        (0, 4, 840),
        (0, 5, 1920),
    ],
    "running": [(7, column, 220 if column == 5 else 120) for column in range(6)],
    "waiting": [(6, column, 260 if column == 5 else 150) for column in range(6)],
    "review": [(8, column, 280 if column == 5 else 150) for column in range(6)],
    "failed": [(5, column, 240 if column == 7 else 140) for column in range(8)],
    "waving": [(3, column, 280 if column == 3 else 140) for column in range(4)],
}

CODEX_SESSION_SCAN_SECONDS = 3.0
CODEX_RUNNING_STALE_SECONDS = 120.0
CODEX_DONE_SECONDS = 8.0
CODEX_OVERLAY_POLL_MS = 100
CODEX_OVERLAY_TITLE = "Codex"
CODEX_OVERLAY_SEARCH_WIDTH = 760
CODEX_OVERLAY_SEARCH_HEIGHT = 440
CODEX_PET_BLUE_MIN = 105
CODEX_PET_CHROMA_MIN = 24
CODEX_PET_BRIGHTNESS_MIN = 55
CODEX_PET_MATCH_MAX_SCORE = 55.0
CODEX_BUBBLE_WINDOW_RECT = (66, 352, 672, 449)
CODEX_BUBBLE_OUTPUT_SIZE = (304, 60)
CODEX_PET_WITH_BUBBLE_MAX_SIZE = (170, 178)
CODEX_BUBBLE_FONT_SIZE = 13
CODEX_BUBBLE_MAX_LINES = 3
MUSE_DISPLAY_WIDTH = 320
MUSE_DISPLAY_HEIGHT = 240
MONITOR_POLL_MS = 500
MONITOR_REPOSITION_DELAY_MS = 150

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
SW_RESTORE = 9
KEYEVENTF_KEYUP = 0x0002

VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12
VK_F13 = 0x7C
VK_OEM_4 = 0xDB
VK_OEM_6 = 0xDD


@dataclass(frozen=True)
class CodexAction:
    name: str
    key: int
    modifiers: tuple[int, ...]
    pet_state: str = "running"


CODEX_ACTIONS: dict[int, CodexAction] = {
    VK_F13 + 0: CodexAction("Dictation", ord("D"), (VK_CONTROL, VK_SHIFT)),
    VK_F13 + 1: CodexAction("Command menu", ord("P"), (VK_CONTROL, VK_SHIFT)),
    VK_F13 + 2: CodexAction("New chat", ord("N"), (VK_CONTROL,)),
    VK_F13 + 3: CodexAction("Quick chat", ord("N"), (VK_CONTROL, VK_MENU)),
    VK_F13 + 4: CodexAction("Open review", ord("G"), (VK_CONTROL, VK_SHIFT), "review"),
    VK_F13 + 5: CodexAction("Voice chat", ord("V"), (VK_CONTROL, VK_SHIFT)),
    VK_F13 + 6: CodexAction("Previous chat", VK_OEM_4, (VK_CONTROL, VK_SHIFT)),
    VK_F13 + 7: CodexAction("Next chat", VK_OEM_6, (VK_CONTROL, VK_SHIFT)),
}


def shortcut_key_events(action: CodexAction, pressed: bool) -> tuple[tuple[int, bool], ...]:
    """Return (virtual key, key-up) events for one edge of a shortcut."""
    if pressed:
        return tuple((key, False) for key in (*action.modifiers, action.key))
    return ((action.key, True),) + tuple((key, True) for key in reversed(action.modifiers))


class Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class Message(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_ulong),
        ("pt", Point),
        ("lPrivate", ctypes.c_ulong),
    ]


class KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class InputValue(ctypes.Union):
    _fields_ = [("ki", KeyboardInput), ("padding", ctypes.c_ubyte * 32)]


class Input(ctypes.Structure):
    _anonymous_ = ("value",)
    _fields_ = [("type", ctypes.c_ulong), ("value", InputValue)]


class WindowsCodexHotkeys:
    """Translate Muse-only global hotkeys into shortcuts for Codex Desktop."""

    HOTKEY_ID_BASE = 0xC0D0
    PTT_RELEASE_POLL_MS = 5
    PTT_MAX_HOLD_SECONDS = 300.0

    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run
        self.registered_ids: list[int] = []
        self.root: tk.Tk | None = None
        self.action_callback: Any = None
        self.action_queue: queue.Queue[tuple[int, CodexAction]] = queue.Queue()
        self.ready = threading.Event()
        self.thread: threading.Thread | None = None
        self.thread_id = 0
        self.start_error: Exception | None = None
        self.dictation_shortcut_down = False
        self.dictation_started_at = 0.0

    def start(self, root: tk.Tk, action_callback: Any) -> None:
        self.root = root
        self.action_callback = action_callback
        if os.name != "nt":
            print("Muse action hotkeys are only available on Windows")
            return
        self.thread = threading.Thread(target=self._message_loop, name="codex-muse-hotkeys", daemon=True)
        self.thread.start()
        if not self.ready.wait(timeout=3.0):
            raise TimeoutError("Windows did not start the Muse hotkey service")
        if self.start_error:
            raise self.start_error
        print("Muse controls ready: F13 through F20")

    def _message_loop(self) -> None:
        try:
            user32 = ctypes.windll.user32
            self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
            modifiers = MOD_NOREPEAT
            for index, virtual_key in enumerate(CODEX_ACTIONS):
                hotkey_id = self.HOTKEY_ID_BASE + index
                if not user32.RegisterHotKey(None, hotkey_id, modifiers, virtual_key):
                    raise OSError(f"Could not register Muse hotkey F{13 + index}")
                self.registered_ids.append(hotkey_id)
            self.ready.set()

            message = Message()
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message != WM_HOTKEY:
                    continue
                index = int(message.wParam) - self.HOTKEY_ID_BASE
                trigger_key = VK_F13 + index
                action = CODEX_ACTIONS.get(trigger_key)
                if action:
                    self.action_queue.put((trigger_key, action))
        except Exception as error:
            self.start_error = error
            self.ready.set()
        finally:
            if os.name == "nt":
                user32 = ctypes.windll.user32
                for hotkey_id in self.registered_ids:
                    user32.UnregisterHotKey(None, hotkey_id)
            self.registered_ids.clear()

    def close(self) -> None:
        if os.name == "nt" and self.dictation_shortcut_down:
            self.send_shortcut_state(CODEX_ACTIONS[VK_F13], False)
            self.dictation_shortcut_down = False
        if os.name == "nt" and self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.0)
        self.thread = None
        self.thread_id = 0

    def poll(self) -> None:
        while True:
            try:
                trigger_key, action = self.action_queue.get_nowait()
            except queue.Empty:
                return
            self.run_action(trigger_key, action)

    def run_action(self, trigger_key: int, action: CodexAction) -> None:
        print(f"Muse action: {action.name}", flush=True)
        if self.action_callback:
            self.action_callback(action)
        if self.dry_run:
            return
        if not self.activate_codex():
            print("Muse action ignored: Codex Desktop window was not found", flush=True)
            return
        if trigger_key == VK_F13:
            self.start_dictation_ptt(trigger_key, action)
            return
        if self.root:
            deadline = time.monotonic() + 1.0
            self.root.after(
                20,
                lambda: self.send_after_trigger_release(trigger_key, action, deadline),
            )

    def start_dictation_ptt(self, trigger_key: int, action: CodexAction) -> None:
        if self.dictation_shortcut_down:
            print("Muse PTT ignored: dictation shortcut is already held", flush=True)
            return
        if not self.send_shortcut_state(action, True):
            return

        self.dictation_shortcut_down = True
        self.dictation_started_at = time.monotonic()
        print("Muse PTT DOWN: Ctrl+Shift+D held", flush=True)
        if self.root:
            self.root.after(
                self.PTT_RELEASE_POLL_MS,
                lambda: self.release_dictation_after_trigger(trigger_key, action),
            )

    def release_dictation_after_trigger(self, trigger_key: int, action: CodexAction) -> None:
        if not self.root or not self.dictation_shortcut_down:
            return

        user32 = ctypes.windll.user32
        if user32.GetAsyncKeyState(trigger_key) & 0x8000:
            if time.monotonic() - self.dictation_started_at < self.PTT_MAX_HOLD_SECONDS:
                self.root.after(
                    self.PTT_RELEASE_POLL_MS,
                    lambda: self.release_dictation_after_trigger(trigger_key, action),
                )
                return

            # Recover from a missing USB release without leaving Ctrl/Shift/D latched.
            self.send_key_up(trigger_key)
            print("Muse PTT: F13 release forced after five minutes", flush=True)

        if self.send_shortcut_state(action, False):
            self.dictation_shortcut_down = False
            print("Muse PTT UP: Ctrl+Shift+D released", flush=True)
            return

        self.root.after(
            20,
            lambda: self.release_dictation_after_trigger(trigger_key, action),
        )

    def send_after_trigger_release(
        self,
        trigger_key: int,
        action: CodexAction,
        deadline: float,
    ) -> None:
        if not self.root:
            return

        user32 = ctypes.windll.user32
        if user32.GetAsyncKeyState(trigger_key) & 0x8000:
            if time.monotonic() < deadline:
                self.root.after(
                    20,
                    lambda: self.send_after_trigger_release(trigger_key, action, deadline),
                )
                return

            # A lost USB release report must not leave F13-F20 latched forever.
            self.send_key_up(trigger_key)
            print(f"Muse trigger F{trigger_key - VK_F13 + 13} release forced", flush=True)
            self.root.after(40, lambda: self.send_shortcut(action))
            return

        self.send_shortcut(action)

    @staticmethod
    def find_codex_main_window() -> int | None:
        user32 = ctypes.windll.user32
        matches: list[tuple[int, int, int]] = []
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)

        def callback(hwnd: int, _data: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            title_length = user32.GetWindowTextLengthW(hwnd)
            title_buffer = ctypes.create_unicode_buffer(title_length + 1)
            user32.GetWindowTextW(hwnd, title_buffer, title_length + 1)
            title = title_buffer.value
            if title not in {"Codex", "ChatGPT"}:
                return True
            class_buffer = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, class_buffer, len(class_buffer))
            if not class_buffer.value.startswith("Chrome_WidgetWin"):
                return True
            rect = Rect()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
                # Current Codex desktop releases use "ChatGPT" for the main
                # window and "Codex" for the smaller floating pet overlay.
                matches.append((1 if title == "ChatGPT" else 0, area, int(hwnd)))
            return True

        callback_ref = callback_type(callback)
        user32.EnumWindows(callback_ref, 0)
        return max(matches)[2] if matches else None

    @staticmethod
    def activate_codex() -> bool:
        user32 = ctypes.windll.user32
        hwnd = WindowsCodexHotkeys.find_codex_main_window()
        if not hwnd:
            return False
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.BringWindowToTop(hwnd)
        return bool(user32.SetForegroundWindow(hwnd))

    @staticmethod
    def send_key_up(virtual_key: int) -> None:
        key_up = Input(
            type=1,
            ki=KeyboardInput(
                wVk=virtual_key,
                wScan=0,
                dwFlags=KEYEVENTF_KEYUP,
                time=0,
                dwExtraInfo=0,
            ),
        )
        ctypes.windll.user32.SendInput(1, ctypes.byref(key_up), ctypes.sizeof(Input))

    @staticmethod
    def send_key_events(events: tuple[tuple[int, bool], ...], label: str) -> bool:
        inputs: list[Input] = []
        for virtual_key, key_up in events:
            inputs.append(
                Input(
                    type=1,
                    ki=KeyboardInput(
                        wVk=virtual_key,
                        wScan=0,
                        dwFlags=KEYEVENTF_KEYUP if key_up else 0,
                        time=0,
                        dwExtraInfo=0,
                    ),
                )
            )

        array_type = Input * len(inputs)
        sent = ctypes.windll.user32.SendInput(len(inputs), array_type(*inputs), ctypes.sizeof(Input))
        if sent != len(inputs):
            print(
                f"Muse action incomplete ({label}): Windows sent {sent}/{len(inputs)} key events",
                flush=True,
            )
            return False
        return True

    @staticmethod
    def send_shortcut_state(action: CodexAction, pressed: bool) -> bool:
        edge = "down" if pressed else "up"
        return WindowsCodexHotkeys.send_key_events(
            shortcut_key_events(action, pressed),
            f"{action.name} {edge}",
        )

    @staticmethod
    def send_shortcut(action: CodexAction) -> bool:
        events = shortcut_key_events(action, True) + shortcut_key_events(action, False)
        if not WindowsCodexHotkeys.send_key_events(events, action.name):
            return False
        print(f"Muse shortcut sent: {action.name}", flush=True)
        return True


@dataclass(frozen=True)
class Monitor:
    index: int
    name: str
    left: int
    top: int
    width: int
    height: int
    primary: bool


class Rect(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", Rect),
        ("rcWork", Rect),
        ("dwFlags", ctypes.c_ulong),
        ("szDevice", ctypes.c_wchar * 32),
    ]


def enumerate_monitors() -> list[Monitor]:
    if os.name != "nt":
        return [Monitor(0, "preview", 0, 0, 320, 240, True)]

    user32 = ctypes.windll.user32
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        pass

    monitors: list[Monitor] = []
    callback_type = ctypes.WINFUNCTYPE(
        ctypes.c_bool,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(Rect),
        ctypes.c_ssize_t,
    )

    def callback(handle: int, _dc: int, _rect: Any, _data: int) -> bool:
        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            rect = info.rcMonitor
            monitors.append(
                Monitor(
                    len(monitors),
                    info.szDevice,
                    rect.left,
                    rect.top,
                    rect.right - rect.left,
                    rect.bottom - rect.top,
                    bool(info.dwFlags & 1),
                )
            )
        return True

    callback_ref = callback_type(callback)
    if not user32.EnumDisplayMonitors(None, None, callback_ref, 0):
        raise OSError("Windows could not enumerate monitors")
    return monitors


def locate_codex_asar(explicit: Path | None) -> Path:
    if explicit:
        path = explicit.expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Codex app.asar not found: {path}")
        return path

    roots = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "WindowsApps",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
    ]
    candidates: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        try:
            candidates.extend(root.glob("OpenAI.Codex_*/app/resources/app.asar"))
            candidates.extend(root.glob("**/Codex*/resources/app.asar"))
        except PermissionError:
            continue
    if os.name == "nt":
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "(Get-AppxPackage OpenAI.Codex | Sort-Object Version -Descending | "
                "Select-Object -First 1 -ExpandProperty InstallLocation)",
            ],
            capture_output=True,
            text=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        install_location = result.stdout.strip()
        if install_location:
            appx_asar = Path(install_location) / "app" / "resources" / "app.asar"
            if appx_asar.is_file():
                candidates.append(appx_asar)
    if not candidates:
        raise FileNotFoundError(
            "Codex Desktop app.asar was not found. Install or update Codex Desktop first."
        )
    return max(candidates, key=lambda path: path.stat().st_mtime)


def read_asar_header(archive: Path) -> tuple[dict[str, Any], int]:
    with archive.open("rb") as stream:
        size_pickle = stream.read(8)
        if len(size_pickle) != 8:
            raise ValueError("Invalid ASAR size header")
        header_size = struct.unpack_from("<I", size_pickle, 4)[0]
        header_pickle = stream.read(header_size)
    if len(header_pickle) != header_size or header_size < 8:
        raise ValueError("Invalid ASAR JSON header")
    string_length = struct.unpack_from("<i", header_pickle, 4)[0]
    header_text = header_pickle[8 : 8 + string_length].decode("utf-8")
    return json.loads(header_text), header_size


CODEX_SPRITESHEET_PATTERN = re.compile(
    r"^(?P<avatar_id>[a-z0-9-]+)-spritesheet-v\d+.*\.webp$"
)


def find_codex_sprites(
    node: dict[str, Any],
    prefix: str = "",
) -> dict[str, tuple[str, dict[str, Any]]]:
    found: dict[str, tuple[str, dict[str, Any]]] = {}
    for name, entry in node.get("files", {}).items():
        path = f"{prefix}/{name}" if prefix else name
        match = CODEX_SPRITESHEET_PATTERN.match(name)
        if match:
            found[match.group("avatar_id")] = (path, entry)
        if "files" in entry:
            found.update(find_codex_sprites(entry, path))
    return found


def find_codex_sprite(node: dict[str, Any], prefix: str = "") -> tuple[str, dict[str, Any]] | None:
    """Return the original Codex sheet for callers using the legacy helper."""
    return find_codex_sprites(node, prefix).get("codex")


def _load_asar_image(
    archive: Path,
    header_size: int,
    relative_path: str,
    info: dict[str, Any],
) -> Image.Image:
    if info.get("unpacked"):
        data = (Path(f"{archive}.unpacked") / relative_path).read_bytes()
    else:
        offset = 8 + header_size + int(info["offset"])
        size = int(info["size"])
        with archive.open("rb") as stream:
            stream.seek(offset)
            data = stream.read(size)
        if len(data) != size:
            raise ValueError(f"Codex pet asset is truncated: {relative_path}")
    return Image.open(io.BytesIO(data)).convert("RGBA")


def _validate_codex_sprite(sheet: Image.Image) -> None:
    expected_width = SPRITE_COLUMNS * SPRITE_WIDTH
    if (
        sheet.width != expected_width
        or sheet.height % SPRITE_HEIGHT != 0
        or sheet.height // SPRITE_HEIGHT < MIN_SPRITE_ROWS
    ):
        raise ValueError(
            f"Unexpected Codex pet sheet size {sheet.size}; expected {expected_width}px wide "
            f"and at least {MIN_SPRITE_ROWS} rows of {SPRITE_HEIGHT}px"
        )


def load_codex_sprites(archive: Path) -> dict[str, Image.Image]:
    header, header_size = read_asar_header(archive)
    found = find_codex_sprites(header)
    if "codex" not in found:
        raise FileNotFoundError("Codex pet spritesheets not found in app.asar")

    sheets: dict[str, Image.Image] = {}
    for avatar_id, (relative_path, info) in sorted(found.items()):
        sheet = _load_asar_image(archive, header_size, relative_path, info)
        _validate_codex_sprite(sheet)
        sheets[avatar_id] = sheet
    print(f"Codex pets: {', '.join(sheets)} from {archive}")
    return sheets


def load_codex_sprite(archive: Path) -> Image.Image:
    return load_codex_sprites(archive)["codex"]


def _largest_component_bbox(mask: Image.Image) -> tuple[int, int, int, int] | None:
    """Return the largest connected region from an 8-bit binary mask."""
    scale = 2
    width = max(1, mask.width // scale)
    height = max(1, mask.height // scale)
    small = mask.resize((width, height), Image.Resampling.NEAREST)
    pixels = small.tobytes()
    visited = bytearray(width * height)
    best_count = 0
    best_bbox: tuple[int, int, int, int] | None = None

    for seed, value in enumerate(pixels):
        if value == 0 or visited[seed]:
            continue
        visited[seed] = 1
        stack = [seed]
        count = 0
        min_x = max_x = seed % width
        min_y = max_y = seed // width
        while stack:
            index = stack.pop()
            x = index % width
            y = index // width
            count += 1
            min_x = min(min_x, x)
            max_x = max(max_x, x)
            min_y = min(min_y, y)
            max_y = max(max_y, y)
            for next_y in range(max(0, y - 1), min(height, y + 2)):
                row = next_y * width
                for next_x in range(max(0, x - 1), min(width, x + 2)):
                    neighbor = row + next_x
                    if pixels[neighbor] and not visited[neighbor]:
                        visited[neighbor] = 1
                        stack.append(neighbor)
        if count > best_count:
            best_count = count
            best_bbox = (
                min_x * scale,
                min_y * scale,
                min(mask.width, (max_x + 1) * scale),
                min(mask.height, (max_y + 1) * scale),
            )
    return best_bbox


def pet_blue_bbox(
    image: Image.Image,
    suppress_thin_noise: bool = False,
) -> tuple[int, int, int, int] | None:
    """Find the saturated blue mascot pixels without depending on NumPy."""
    red, green, blue = image.convert("RGB").split()
    blue_level = blue.point(lambda value: 255 if value > CODEX_PET_BLUE_MIN else 0)
    blue_over_red = ImageChops.subtract(blue, red).point(lambda value: 255 if value > 18 else 0)
    blue_over_green = ImageChops.subtract(blue, green).point(lambda value: 255 if value > 5 else 0)
    mask = ImageChops.multiply(blue_level, blue_over_red)
    mask = ImageChops.multiply(mask, blue_over_green)
    if not suppress_thin_noise:
        return mask.getbbox()

    connected_mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(9))
    component_bbox = _largest_component_bbox(connected_mask)
    if component_bbox is None:
        return None
    component_mask = mask.crop(component_bbox)
    local_bbox = component_mask.getbbox()
    if local_bbox is None:
        return None
    left = component_bbox[0] + local_bbox[0]
    top = component_bbox[1] + local_bbox[1]
    right = component_bbox[0] + local_bbox[2]
    bottom = component_bbox[1] + local_bbox[3]
    return (
        max(0, left),
        max(0, top),
        min(image.width, right),
        min(image.height, bottom),
    )


def pet_color_bbox(
    image: Image.Image,
    suppress_thin_noise: bool = False,
) -> tuple[int, int, int, int] | None:
    """Find a pet's chromatic pixels independently of its selected palette."""
    red, green, blue = image.convert("RGB").split()
    brightest = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    darkest = ImageChops.darker(ImageChops.darker(red, green), blue)
    chroma = ImageChops.subtract(brightest, darkest).point(
        lambda value: 255 if value > CODEX_PET_CHROMA_MIN else 0
    )
    bright_enough = brightest.point(
        lambda value: 255 if value > CODEX_PET_BRIGHTNESS_MIN else 0
    )
    mask = ImageChops.multiply(chroma, bright_enough)
    if not suppress_thin_noise:
        return mask.getbbox()

    cleaned_mask = mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(5))
    cleaned_bbox = cleaned_mask.getbbox()
    if cleaned_bbox is None:
        return None
    local_bbox = mask.crop(cleaned_bbox).getbbox()
    if local_bbox is None:
        return None
    return (
        cleaned_bbox[0] + local_bbox[0],
        cleaned_bbox[1] + local_bbox[1],
        cleaned_bbox[0] + local_bbox[2],
        cleaned_bbox[1] + local_bbox[3],
    )


def read_codex_desktop_settings(config_path: Path) -> tuple[str | None, int]:
    """Read the live pet selection and size from Codex's desktop settings."""
    try:
        with config_path.open("rb") as stream:
            config = tomllib.load(stream)
    except (OSError, tomllib.TOMLDecodeError):
        return None, 112

    desktop = config.get("desktop")
    if not isinstance(desktop, dict):
        return None, 112
    avatar_id = desktop.get("selected-avatar-id")
    if not isinstance(avatar_id, str) or not avatar_id.strip():
        avatar_id = None
    pet_size = desktop.get("avatar-overlay-mascot-width-px", 112)
    if not isinstance(pet_size, (int, float)):
        pet_size = 112
    return avatar_id, max(80, min(224, round(pet_size)))


class CodexPetSelection:
    """Watch the Codex desktop setting while rendering without its pet window."""

    def __init__(
        self,
        sheets: dict[str, Image.Image],
        config_path: Path,
        active_avatar_id: str,
    ):
        self.sheets = sheets
        self.config_path = config_path
        self.active_avatar_id = active_avatar_id
        self.config_mtime_ns: int | None = None

    def poll(self, force: bool = False) -> tuple[str, Image.Image] | None:
        try:
            mtime_ns = self.config_path.stat().st_mtime_ns
        except OSError:
            return None
        if not force and mtime_ns == self.config_mtime_ns:
            return None
        self.config_mtime_ns = mtime_ns

        avatar_id, _pet_width = read_codex_desktop_settings(self.config_path)
        if avatar_id is None or avatar_id == self.active_avatar_id:
            return None
        sheet = self.sheets.get(avatar_id)
        if sheet is None:
            return None
        self.active_avatar_id = avatar_id
        return avatar_id, sheet


def bubble_crop_for_overlay(
    capture: Image.Image,
    capture_offset: tuple[int, int],
) -> Image.Image | None:
    """Crop the activity bubble from its stable overlay-window coordinates."""
    offset_x, offset_y = capture_offset
    window_left, window_top, window_right, window_bottom = CODEX_BUBBLE_WINDOW_RECT
    left = window_left - offset_x
    top = window_top - offset_y
    right = window_right - offset_x
    bottom = window_bottom - offset_y
    if left < 0 or top < 0 or right > capture.width or bottom > capture.height:
        return None

    bubble = capture.crop((left, top, right, bottom)).convert("RGB")
    histogram = bubble.convert("L").histogram()
    dark_pixels = sum(histogram[:145])
    minimum_text_pixels = max(32, bubble.width * bubble.height // 500)
    return bubble if dark_pixels >= minimum_text_pixels else None


def visible_assistant_text(payload: dict[str, Any]) -> str:
    """Return only assistant text that is visible in the Codex conversation."""
    if payload.get("type") != "message" or payload.get("role") != "assistant":
        return ""
    parts: list[str] = []
    for item in payload.get("content", []):
        if not isinstance(item, dict) or item.get("type") not in {"output_text", "text"}:
            continue
        value = item.get("text")
        if isinstance(value, str):
            normalized = " ".join(value.split())
            if normalized:
                parts.append(normalized)
    return " ".join(parts)


def _bubble_font() -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "segoeui.ttf",
        Path("DejaVuSans.ttf"),
    ]
    for candidate in candidates:
        try:
            return ImageFont.truetype(str(candidate), CODEX_BUBBLE_FONT_SIZE)
        except OSError:
            continue
    return ImageFont.load_default()


def render_text_bubble(text: str) -> Image.Image | None:
    normalized = " ".join(text.split())
    if not normalized:
        return None

    width, height = CODEX_BUBBLE_OUTPUT_SIZE
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    font = _bubble_font()
    max_text_width = width - 20
    words = normalized.split(" ")
    lines: list[str] = []
    current = ""
    overflow = False
    for word in words:
        candidate = word if not current else f"{current} {word}"
        if draw.textbbox((0, 0), candidate, font=font)[2] <= max_text_width:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = word
        if len(lines) >= CODEX_BUBBLE_MAX_LINES:
            overflow = True
            break
    if current and len(lines) < CODEX_BUBBLE_MAX_LINES:
        lines.append(current)
    elif current:
        overflow = True

    if overflow and lines:
        suffix = "..."
        last = lines[-1]
        while last and draw.textbbox((0, 0), last + suffix, font=font)[2] > max_text_width:
            last = last[:-1].rstrip()
        lines[-1] = (last + suffix) if last else suffix

    for index, line in enumerate(lines):
        if draw.textbbox((0, 0), line, font=font)[2] <= max_text_width:
            continue
        shortened = line
        while shortened and draw.textbbox((0, 0), shortened + "...", font=font)[2] > max_text_width:
            shortened = shortened[:-1].rstrip()
        lines[index] = (shortened + "...") if shortened else "..."

    line_height = max(12, draw.textbbox((0, 0), "Ag", font=font)[3] + 1)
    text_height = line_height * len(lines)
    y = max(3, (height - text_height) // 2)
    for line in lines:
        draw.text((10, y), line, fill="#18212d", font=font)
        y += line_height
    return image


@dataclass(frozen=True)
class PetFrameTemplate:
    row: int
    column: int
    image: Image.Image
    opaque_mask: Image.Image
    color_bbox: tuple[int, int, int, int]


class CodexOverlayMirror:
    """Mirror the exact frame rendered by Codex's transparent pet window."""

    def __init__(
        self,
        sheets: Image.Image | dict[str, Image.Image],
        config_path: Path | None = None,
    ):
        if isinstance(sheets, Image.Image):
            sheets = {"codex": sheets}
        if not sheets:
            raise ValueError("At least one Codex pet spritesheet is required")
        self.sheets = dict(sheets)
        self.default_sheet = self.sheets.get("codex", next(iter(self.sheets.values())))
        self.active_avatar_id = "codex"
        self.sheet: Image.Image | None = self.sheets.get("codex", self.default_sheet)
        self.pet_width_css = 112
        self.config_path = config_path or Path.home() / ".codex" / "config.toml"
        self.config_mtime_ns: int | None = None
        self.hwnd: int | None = None
        self.frame_size = (0, 0)
        self.templates: list[PetFrameTemplate] = []
        self.template_cache: dict[
            tuple[str, tuple[int, int]], list[PetFrameTemplate]
        ] = {}
        self.last_frame: Image.Image | None = None
        self.available = False
        self.next_window_scan_at = 0.0
        self.reported_window = False
        self._refresh_selected_avatar(None, force=True)

    def _refresh_selected_avatar(
        self,
        fallback_bubble: Image.Image | None,
        force: bool = False,
    ) -> bool:
        try:
            mtime_ns = self.config_path.stat().st_mtime_ns
        except OSError:
            return False
        if not force and mtime_ns == self.config_mtime_ns:
            return False

        avatar_id, pet_width_css = read_codex_desktop_settings(self.config_path)
        if avatar_id is None:
            return False
        self.config_mtime_ns = mtime_ns
        size_changed = pet_width_css != self.pet_width_css
        avatar_changed = avatar_id != self.active_avatar_id
        self.pet_width_css = pet_width_css
        if not avatar_changed and not size_changed:
            return False

        if avatar_changed:
            self.active_avatar_id = avatar_id
            self.sheet = self.sheets.get(avatar_id)
            print(f"Codex pet selected: {avatar_id}", flush=True)
        self.frame_size = (0, 0)
        self.templates = []
        self.last_frame = None
        if self.sheet is not None:
            idle = self.sheet.crop((0, 0, SPRITE_WIDTH, SPRITE_HEIGHT))
            self.last_frame = self._compose_muse_frame(idle, fallback_bubble)
        return True

    def _rendered_frame_size(self) -> tuple[int, int]:
        dpi = 96
        if self.hwnd:
            try:
                dpi = int(ctypes.windll.user32.GetDpiForWindow(self.hwnd)) or 96
            except (AttributeError, OSError):
                pass
        width = max(1, round(self.pet_width_css * dpi / 96))
        return width, max(1, round(width * SPRITE_HEIGHT / SPRITE_WIDTH))

    @staticmethod
    def _window_title(hwnd: int) -> str:
        user32 = ctypes.windll.user32
        length = user32.GetWindowTextLengthW(hwnd)
        value = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, value, length + 1)
        return value.value

    @staticmethod
    def _window_class(hwnd: int) -> str:
        value = ctypes.create_unicode_buffer(256)
        ctypes.windll.user32.GetClassNameW(hwnd, value, len(value))
        return value.value

    def _find_overlay_window(self) -> int | None:
        if os.name != "nt":
            return None
        user32 = ctypes.windll.user32
        matches: list[int] = []
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)

        def callback(hwnd: int, _data: int) -> bool:
            if (
                user32.IsWindowVisible(hwnd)
                and self._window_title(hwnd) == CODEX_OVERLAY_TITLE
                and self._window_class(hwnd).startswith("Chrome_WidgetWin")
            ):
                rect = Rect()
                if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    width = rect.right - rect.left
                    height = rect.bottom - rect.top
                    if width >= 200 and height >= 200:
                        matches.append(int(hwnd))
            return True

        callback_ref = callback_type(callback)
        user32.EnumWindows(callback_ref, 0)
        return matches[0] if matches else None

    def _window_rect(self) -> tuple[int, int, int, int] | None:
        if not self.hwnd or not ctypes.windll.user32.IsWindow(self.hwnd):
            return None
        rect = Rect()
        if not ctypes.windll.user32.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            return None
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return None
        return rect.left, rect.top, rect.right, rect.bottom

    def _build_templates(self, frame_size: tuple[int, int]) -> None:
        if frame_size == self.frame_size:
            return
        cache_key = (self.active_avatar_id, frame_size)
        cached = self.template_cache.get(cache_key)
        if cached is not None:
            self.frame_size = frame_size
            self.templates = cached
            return
        templates: list[PetFrameTemplate] = []
        if self.sheet is None:
            self.frame_size = frame_size
            self.templates = templates
            return
        for row in range(self.sheet.height // SPRITE_HEIGHT):
            for column in range(SPRITE_COLUMNS):
                left = column * SPRITE_WIDTH
                top = row * SPRITE_HEIGHT
                tile = self.sheet.crop(
                    (left, top, left + SPRITE_WIDTH, top + SPRITE_HEIGHT)
                )
                if tile.getbbox() is None:
                    continue
                rendered = tile.resize(frame_size, Image.Resampling.BILINEAR)
                color_bbox = pet_color_bbox(rendered, suppress_thin_noise=True)
                if color_bbox is None:
                    continue
                opaque_mask = rendered.getchannel("A").point(
                    lambda value: 255 if value >= 240 else 0
                )
                templates.append(
                    PetFrameTemplate(row, column, rendered, opaque_mask, color_bbox)
                )
        self.frame_size = frame_size
        self.templates = templates
        self.template_cache[cache_key] = templates

    @staticmethod
    def _extract_live_pet(
        capture: Image.Image,
        actual_bbox: tuple[int, int, int, int],
    ) -> Image.Image:
        """Extract the rendered pet when sprite matching rejects a valid pose."""
        left, top, right, bottom = actual_bbox
        width = right - left
        height = bottom - top
        margin_x = max(12, round(width * 0.12))
        margin_top = max(8, round(height * 0.08))
        margin_bottom = max(12, round(height * 0.12))
        crop_rect = (
            max(0, left - margin_x),
            max(0, top - margin_top),
            min(capture.width, right + margin_x),
            min(capture.height, bottom + margin_bottom),
        )
        pet = capture.crop(crop_rect).convert("RGBA")
        red, green, blue = pet.convert("RGB").split()
        lightest_background = ImageChops.darker(ImageChops.darker(red, green), blue)
        alpha = lightest_background.point(
            lambda value: max(0, min(255, (250 - value) * 16))
        )
        pet.putalpha(alpha)
        return pet

    def _match_frame_with_bbox(
        self,
        capture: Image.Image,
        frame_size: tuple[int, int] | None = None,
    ) -> tuple[Image.Image | None, tuple[int, int, int, int] | None]:
        actual_bbox = pet_color_bbox(capture, suppress_thin_noise=True)
        if actual_bbox is None:
            return None, None
        actual_width = actual_bbox[2] - actual_bbox[0]
        actual_height = actual_bbox[3] - actual_bbox[1]
        frame_size = frame_size or (SPRITE_WIDTH, SPRITE_HEIGHT)
        self._build_templates(frame_size)

        best_score = float("inf")
        best_frame: Image.Image | None = None
        for template in self.templates:
            color_bbox = template.color_bbox
            template_width = color_bbox[2] - color_bbox[0]
            template_height = color_bbox[3] - color_bbox[1]
            dimension_error = abs(actual_width - template_width) + abs(actual_height - template_height)
            maximum_dimension_error = max(14, round((actual_width + actual_height) * 0.08))
            if dimension_error > maximum_dimension_error:
                continue

            origin_x = round(
                (actual_bbox[0] + actual_bbox[2] - color_bbox[0] - color_bbox[2]) / 2
            )
            origin_y = round(
                (actual_bbox[1] + actual_bbox[3] - color_bbox[1] - color_bbox[3]) / 2
            )
            frame_width, frame_height = frame_size
            if (
                origin_x < 0
                or origin_y < 0
                or origin_x + frame_width > capture.width
                or origin_y + frame_height > capture.height
            ):
                continue

            screen_frame = capture.crop(
                (origin_x, origin_y, origin_x + frame_width, origin_y + frame_height)
            )
            difference = ImageChops.difference(screen_frame, template.image.convert("RGB"))
            channel_means = ImageStat.Stat(difference, mask=template.opaque_mask).mean
            score = sum(channel_means) + 4.0 * dimension_error
            if score < best_score:
                best_score = score
                best_frame = template.image

        if best_score <= CODEX_PET_MATCH_MAX_SCORE:
            return best_frame, actual_bbox
        return self._extract_live_pet(capture, actual_bbox), actual_bbox

    def _match_frame(self, capture: Image.Image) -> Image.Image | None:
        frame, _bbox = self._match_frame_with_bbox(capture)
        return frame

    @staticmethod
    def _compose_muse_frame(
        pet: Image.Image,
        bubble: Image.Image | None,
    ) -> Image.Image:
        frame = Image.new("RGBA", (320, 240), "#0d1117")
        if bubble is None:
            frame.alpha_composite(
                pet,
                ((320 - pet.width) // 2, (240 - pet.height) // 2),
            )
            return frame

        bubble_width, bubble_height = CODEX_BUBBLE_OUTPUT_SIZE
        rendered_bubble = bubble.resize(
            (bubble_width, bubble_height),
            Image.Resampling.LANCZOS,
        ).convert("RGBA")
        bubble_mask = Image.new("L", (bubble_width, bubble_height), 0)
        ImageDraw.Draw(bubble_mask).rounded_rectangle(
            (0, 0, bubble_width - 1, bubble_height - 1),
            radius=bubble_height // 2,
            fill=255,
        )
        rendered_bubble.putalpha(bubble_mask)
        frame.alpha_composite(rendered_bubble, ((320 - bubble_width) // 2, 4))

        rendered_pet = pet.copy()
        rendered_pet.thumbnail(CODEX_PET_WITH_BUBBLE_MAX_SIZE, Image.Resampling.LANCZOS)
        frame.alpha_composite(
            rendered_pet,
            ((320 - rendered_pet.width) // 2, 58),
        )
        return frame

    def capture_frame(self, fallback_bubble: Image.Image | None = None) -> Image.Image | None:
        if os.name != "nt":
            return None
        if self._refresh_selected_avatar(fallback_bubble):
            return self.last_frame
        now = time.monotonic()
        if self.hwnd is None and now >= self.next_window_scan_at:
            self.next_window_scan_at = now + 2.0
            self.hwnd = self._find_overlay_window()
        rect = self._window_rect()
        if rect is None:
            self.hwnd = None
            self.available = False
            return self.last_frame

        left, top, right, bottom = rect
        search_left = max(left, right - CODEX_OVERLAY_SEARCH_WIDTH)
        search_top = max(top, bottom - CODEX_OVERLAY_SEARCH_HEIGHT)
        capture = ImageGrab.grab(
            bbox=(search_left, search_top, right, bottom),
            include_layered_windows=True,
            all_screens=True,
        ).convert("RGB")
        pet, pet_bbox = self._match_frame_with_bbox(capture, self._rendered_frame_size())
        if pet is not None and pet_bbox is not None:
            bubble = bubble_crop_for_overlay(
                capture,
                (search_left - left, search_top - top),
            )
            if bubble is None:
                bubble = fallback_bubble
            self.last_frame = self._compose_muse_frame(pet, bubble)
            self.available = True
            if not self.reported_window:
                print("Mirroring the live Codex pet window and activity bubble")
                self.reported_window = True
        return self.last_frame


def find_muse_monitor(
    monitors: list[Monitor],
    requested: int | None = None,
    preferred_name: str | None = None,
) -> Monitor | None:
    """Find the Muse display without falling back to an unrelated monitor."""
    if preferred_name:
        named = next(
            (monitor for monitor in monitors if monitor.name == preferred_name),
            None,
        )
        if named is not None:
            return named

        # Windows can assign a new display name after a driver reconnect.
        exact = [
            monitor
            for monitor in monitors
            if not monitor.primary
            and (monitor.width, monitor.height)
            == (MUSE_DISPLAY_WIDTH, MUSE_DISPLAY_HEIGHT)
        ]
        return exact[0] if exact else None

    if requested is not None:
        return next(
            (monitor for monitor in monitors if monitor.index == requested),
            None,
        )

    exact = [
        monitor
        for monitor in monitors
        if not monitor.primary
        and (monitor.width, monitor.height)
        == (MUSE_DISPLAY_WIDTH, MUSE_DISPLAY_HEIGHT)
    ]
    return exact[0] if exact else None


def choose_monitor(
    monitors: list[Monitor], requested: int | None, preview: bool
) -> Monitor | None:
    if not preview:
        return find_muse_monitor(monitors, requested=requested)
    if not monitors:
        return Monitor(0, "preview", 80, 80, MUSE_DISPLAY_WIDTH, MUSE_DISPLAY_HEIGHT, True)
    primary = next((monitor for monitor in monitors if monitor.primary), monitors[0])
    return Monitor(
        primary.index,
        "preview",
        primary.left + 80,
        primary.top + 80,
        MUSE_DISPLAY_WIDTH,
        MUSE_DISPLAY_HEIGHT,
        True,
    )


class CodexSessionState:
    """Infer a pet animation from the append-only Codex Desktop session log."""

    def __init__(self, sessions_root: Path):
        self.sessions_root = sessions_root.expanduser()
        self.path: Path | None = None
        self.offset = 0
        self.partial = b""
        self.state = "idle"
        self.state_changed_at = time.monotonic()
        self.next_scan_at = 0.0
        self.last_assistant_text = ""

    def set_state(self, state: str) -> None:
        if state in ANIMATIONS and state != self.state:
            self.state = state
            self.state_changed_at = time.monotonic()

    def find_latest_session(self) -> Path | None:
        if not self.sessions_root.is_dir():
            return None
        latest_path: Path | None = None
        latest_mtime = -1.0
        try:
            for path in self.sessions_root.rglob("*.jsonl"):
                try:
                    mtime = path.stat().st_mtime
                except OSError:
                    continue
                if mtime > latest_mtime:
                    latest_path = path
                    latest_mtime = mtime
        except OSError:
            return None
        return latest_path

    def select_session(self, path: Path) -> None:
        if path == self.path:
            return
        self.path = path
        self.partial = b""
        try:
            size = path.stat().st_size
        except OSError:
            self.offset = 0
            return
        self.offset = max(0, size - 256 * 1024)
        if self.offset:
            try:
                with path.open("rb") as stream:
                    stream.seek(self.offset)
                    stream.readline()
                    self.offset = stream.tell()
            except OSError:
                self.offset = 0

    def consume(self, record: dict[str, Any]) -> None:
        record_type = record.get("type")
        payload = record.get("payload")
        if not isinstance(payload, dict):
            return
        payload_type = payload.get("type")

        if record_type == "event_msg":
            if payload_type in {"turn_aborted", "error"}:
                self.set_state("failed")
            elif payload_type in {"user_message", "agent_reasoning"}:
                self.set_state("running")
            elif payload_type == "agent_message":
                self.set_state("waving" if payload.get("phase") == "final" else "running")
            elif payload_type in {"approval_request", "request_user_input"}:
                self.set_state("waiting")
            return

        if record_type != "response_item":
            return
        if payload_type == "message":
            if payload.get("role") == "assistant":
                text = visible_assistant_text(payload)
                if text:
                    self.last_assistant_text = text
                self.set_state("waving" if payload.get("phase") == "final" else "running")
            elif payload.get("role") == "user":
                self.set_state("running")
        elif payload_type == "custom_tool_call":
            name = str(payload.get("name", ""))
            self.set_state("waiting" if name == "request_user_input" else "running")
        elif payload_type in {
            "custom_tool_call_output",
            "function_call",
            "function_call_output",
            "reasoning",
        }:
            self.set_state("running")

    def read_appended_records(self) -> None:
        if not self.path:
            return
        try:
            size = self.path.stat().st_size
            if size < self.offset:
                self.offset = 0
                self.partial = b""
            with self.path.open("rb") as stream:
                stream.seek(self.offset)
                data = stream.read()
                self.offset = stream.tell()
        except OSError:
            return
        if not data:
            return
        lines = (self.partial + data).split(b"\n")
        self.partial = lines.pop()
        for line in lines:
            if not line.strip():
                continue
            try:
                record = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(record, dict):
                self.consume(record)

    def poll(self) -> str:
        now = time.monotonic()
        if now >= self.next_scan_at:
            self.next_scan_at = now + CODEX_SESSION_SCAN_SECONDS
            latest = self.find_latest_session()
            if latest:
                self.select_session(latest)
        self.read_appended_records()
        if self.state == "waving" and now - self.state_changed_at >= CODEX_DONE_SECONDS:
            self.set_state("idle")
        if self.state == "running" and self.path:
            try:
                stale = time.time() - self.path.stat().st_mtime
            except OSError:
                stale = 0
            if stale >= CODEX_RUNNING_STALE_SECONDS:
                self.set_state("idle")
        return self.state


class PetWindow:
    def __init__(
        self,
        sheet: Image.Image,
        monitor: Monitor | None,
        preview: bool,
        requested_monitor: int | None,
        initial_state: str,
        state_file: Path | None,
        session_state: CodexSessionState | None,
        hotkeys: WindowsCodexHotkeys,
        overlay_mirror: CodexOverlayMirror | None,
        pet_selection: CodexPetSelection | None,
    ):
        self.sheet = sheet
        self.monitor = monitor
        self.preview = preview
        self.requested_monitor = requested_monitor
        self.preferred_monitor_name = monitor.name if monitor and not preview else None
        self.display_connected = monitor is not None
        self.monitor_error_reported = False
        self.state = initial_state
        self.state_file = state_file
        self.session_state = session_state
        self.hotkeys = hotkeys
        self.overlay_mirror = overlay_mirror
        self.pet_selection = pet_selection
        self.manual_until = 0.0
        self.frame_index = 0
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Codex Muse Pet")
        self.root.configure(background="#0d1117")
        self.root.resizable(False, False)
        self.root.minsize(MUSE_DISPLAY_WIDTH, MUSE_DISPLAY_HEIGHT)
        self.root.maxsize(MUSE_DISPLAY_WIDTH, MUSE_DISPLAY_HEIGHT)
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(cursor="none")
        self.label = tk.Label(self.root, borderwidth=0, background="#0d1117")
        self.label.pack(fill="both", expand=True)
        self.photo: ImageTk.PhotoImage | None = None
        self.root.bind("<Escape>", lambda _event: self.close())
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("1", lambda _event: self.set_state("idle", manual=True))
        self.root.bind("2", lambda _event: self.set_state("running", manual=True))
        self.root.bind("3", lambda _event: self.set_state("waiting", manual=True))
        self.root.bind("4", lambda _event: self.set_state("review", manual=True))
        self.root.bind("5", lambda _event: self.set_state("failed", manual=True))
        if monitor is not None:
            self.attach_monitor(monitor, announce=False)

    @staticmethod
    def monitor_geometry(monitor: Monitor) -> str:
        return (
            f"{MUSE_DISPLAY_WIDTH}x{MUSE_DISPLAY_HEIGHT}"
            f"{monitor.left:+d}{monitor.top:+d}"
        )

    def enforce_monitor_geometry(self, expected_name: str) -> None:
        monitor = self.monitor
        if (
            not self.display_connected
            or monitor is None
            or monitor.name != expected_name
        ):
            return
        self.root.geometry(self.monitor_geometry(monitor))
        self.root.attributes("-topmost", True)
        self.root.lift()

    def attach_monitor(self, monitor: Monitor, announce: bool) -> None:
        was_connected = self.display_connected
        self.monitor = monitor
        self.display_connected = True
        if not self.preview:
            self.preferred_monitor_name = monitor.name
        geometry = self.monitor_geometry(monitor)
        self.root.geometry(geometry)
        self.root.deiconify()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.geometry(geometry)
        self.root.lift()
        self.root.after(
            MONITOR_REPOSITION_DELAY_MS,
            lambda name=monitor.name: self.enforce_monitor_geometry(name),
        )
        if announce or not was_connected:
            print(
                f"Muse display connected: {monitor.name} "
                f"at {monitor.left},{monitor.top} ({MUSE_DISPLAY_WIDTH}x{MUSE_DISPLAY_HEIGHT})",
                flush=True,
            )

    def detach_monitor(self) -> None:
        if self.display_connected:
            print("Muse display disconnected; waiting for reconnect", flush=True)
        self.display_connected = False
        self.monitor = None
        self.root.withdraw()

    def poll_monitor(self) -> None:
        if self.preview:
            return
        try:
            monitors = enumerate_monitors()
            self.monitor_error_reported = False
        except OSError as error:
            if not self.monitor_error_reported:
                print(f"Monitor enumeration failed: {error}", flush=True)
                self.monitor_error_reported = True
            self.root.after(MONITOR_POLL_MS, self.poll_monitor)
            return

        monitor = find_muse_monitor(
            monitors,
            requested=self.requested_monitor,
            preferred_name=self.preferred_monitor_name,
        )
        if monitor is None:
            self.detach_monitor()
        else:
            geometry_changed = self.monitor != monitor
            window_changed = (
                self.root.winfo_width() != MUSE_DISPLAY_WIDTH
                or self.root.winfo_height() != MUSE_DISPLAY_HEIGHT
                or self.root.winfo_x() != monitor.left
                or self.root.winfo_y() != monitor.top
            )
            if not self.display_connected or geometry_changed or window_changed:
                self.attach_monitor(monitor, announce=not self.display_connected)
        self.root.after(MONITOR_POLL_MS, self.poll_monitor)

    def set_state(self, state: str, manual: bool = False) -> None:
        if manual:
            self.manual_until = time.monotonic() + 5.0
        if state in ANIMATIONS and state != self.state:
            print(f"Pet state: {state}")
            self.state = state
            self.frame_index = 0

    def poll_state(self) -> None:
        if self.pet_selection:
            selected = self.pet_selection.poll()
            if selected is not None:
                avatar_id, self.sheet = selected
                self.frame_index = 0
                print(f"Codex pet selected: {avatar_id}", flush=True)
        if self.state_file and self.state_file.is_file():
            try:
                self.set_state(self.state_file.read_text(encoding="utf-8").strip().lower())
            except OSError:
                pass
        elif self.session_state and time.monotonic() >= self.manual_until:
            self.set_state(self.session_state.poll())
        self.root.after(300, self.poll_state)

    def handle_action(self, action: CodexAction) -> None:
        if not self.overlay_mirror or not self.overlay_mirror.available:
            self.set_state(action.pet_state, manual=True)

    def poll_hotkeys(self) -> None:
        self.hotkeys.poll()
        self.root.after(20, self.poll_hotkeys)

    def close(self) -> None:
        self.hotkeys.close()
        self.root.destroy()

    def animate(self) -> None:
        fallback_bubble = (
            render_text_bubble(self.session_state.last_assistant_text)
            if self.session_state
            else None
        )
        if self.overlay_mirror:
            mirrored_frame = self.overlay_mirror.capture_frame(fallback_bubble)
            if mirrored_frame is not None:
                self.photo = ImageTk.PhotoImage(mirrored_frame)
                self.label.configure(image=self.photo)
                self.root.after(CODEX_OVERLAY_POLL_MS, self.animate)
                return

        frames = ANIMATIONS[self.state]
        row, column, duration = frames[self.frame_index]
        left = column * SPRITE_WIDTH
        top = row * SPRITE_HEIGHT
        fallback_sheet = (
            self.overlay_mirror.sheet
            if self.overlay_mirror and self.overlay_mirror.sheet is not None
            else self.sheet
        )
        pet = fallback_sheet.crop((left, top, left + SPRITE_WIDTH, top + SPRITE_HEIGHT))
        frame = CodexOverlayMirror._compose_muse_frame(pet, fallback_bubble)
        self.photo = ImageTk.PhotoImage(frame)
        self.label.configure(image=self.photo)
        self.frame_index = (self.frame_index + 1) % len(frames)
        self.root.after(duration, self.animate)

    def run(self) -> None:
        self.hotkeys.start(self.root, self.handle_action)
        self.animate()
        self.poll_state()
        self.poll_hotkeys()
        if not self.preview:
            self.poll_monitor()
        self.root.mainloop()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-asar", type=Path, help="Path to Codex app.asar")
    parser.add_argument("--monitor", type=int, help="Windows monitor index")
    parser.add_argument("--preview", action="store_true", help="Open a 320x240 preview on the primary monitor")
    parser.add_argument("--list-monitors", action="store_true", help="List monitors and exit")
    parser.add_argument("--state", choices=sorted(ANIMATIONS), default="idle")
    parser.add_argument("--state-file", type=Path, help="Optional text file containing the current animation state")
    parser.add_argument("--no-auto-state", action="store_true", help="Do not follow local Codex session activity")
    mirror_group = parser.add_mutually_exclusive_group()
    mirror_group.add_argument(
        "--overlay-mirror",
        action="store_true",
        help="Mirror the visible Codex pet window instead of rendering independently",
    )
    mirror_group.add_argument(
        "--no-overlay-mirror",
        dest="overlay_mirror",
        action="store_false",
        help="Render independently from task logs (the default)",
    )
    parser.add_argument("--sessions-root", type=Path, help="Override the Codex sessions directory")
    parser.add_argument(
        "--dry-run-actions",
        action="store_true",
        help="Log Muse hotkeys without activating Codex or sending its shortcut",
    )
    parser.set_defaults(overlay_mirror=False)
    return parser.parse_args(argv)


def main() -> int:
    args = parse_args()
    monitors = enumerate_monitors()
    for monitor in monitors:
        role = "primary" if monitor.primary else "secondary"
        print(
            f"Monitor {monitor.index}: {monitor.name} {monitor.width}x{monitor.height} "
            f"at {monitor.left},{monitor.top} ({role})"
        )
    if args.list_monitors:
        return 0

    archive = locate_codex_asar(args.app_asar)
    sheets = load_codex_sprites(archive)
    config_path = Path.home() / ".codex" / "config.toml"
    selected_avatar_id, _pet_width = read_codex_desktop_settings(config_path)
    sheet = sheets.get(selected_avatar_id or "codex", sheets["codex"])
    monitor = choose_monitor(monitors, args.monitor, args.preview)
    if monitor is None:
        requested = f" {args.monitor}" if args.monitor is not None else ""
        print(
            f"Muse monitor{requested} is not connected; waiting for a 320x240 display",
            flush=True,
        )
    else:
        print(f"Using monitor {monitor.index}: {monitor.name} at {monitor.left},{monitor.top}")
    sessions_root = args.sessions_root or Path.home() / ".codex" / "sessions"
    session_state = None if args.no_auto_state or args.state_file else CodexSessionState(sessions_root)
    if session_state:
        print(f"Following Codex activity in {sessions_root}")
    hotkeys = WindowsCodexHotkeys(dry_run=args.dry_run_actions)
    overlay_mirror = (
        None
        if not args.overlay_mirror or args.state_file or args.no_auto_state
        else CodexOverlayMirror(sheets)
    )
    pet_selection = (
        CodexPetSelection(sheets, config_path, selected_avatar_id or "codex")
        if overlay_mirror is None
        else None
    )
    PetWindow(
        sheet,
        monitor,
        args.preview,
        args.monitor,
        args.state,
        args.state_file,
        session_state,
        hotkeys,
        overlay_mirror,
        pet_selection,
    ).run()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
