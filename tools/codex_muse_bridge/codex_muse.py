#!/usr/bin/env python3
"""Display the locally installed Codex pet on the Muse Radio USB monitor."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import io
import json
import math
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

from windows_media import (
    MEDIA_REASON_DICTATION,
    MEDIA_REASON_LIVE,
    WindowsMediaPauseController,
)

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
CODEX_REALTIME_LOG_SCAN_SECONDS = 0.5
CODEX_REALTIME_POLL_MS = 150
CODEX_REALTIME_ORB_FRAME_MS = 120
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
HOTKEY_RETRY_SECONDS = 5.0
STATUS_HEARTBEAT_MS = 1000
STATUS_MIN_WRITE_SECONDS = 0.5
NATIVE_OVERLAY_PROCESS = "ChatGPT.exe"
NATIVE_REFLOW_TIMEOUT_SECONDS = 3.0
NATIVE_CENTER_TIMEOUT_SECONDS = 3.0
NATIVE_CENTER_TOLERANCE_PX = 2
NATIVE_PET_DEFAULT_WIDTH = 112
NATIVE_PET_MIN_WIDTH = 80
NATIVE_PET_MAX_WIDTH = 224
NATIVE_PET_RAISE_RATIO = 0.15
NATIVE_PET_LOWER_FINE_TUNE_PX = 10
# Codex's mascot box is geometrically centered horizontally. Seven vertical
# pixels account for its transparent sprite edge and the native activity
# indicator below the mascot on the small 320x240 panel. Start with a 15% lift
# for the native activity bubble, then lower it by ten pixels for visual balance.
NATIVE_CENTER_OPTICAL_X = 0
NATIVE_CENTER_OPTICAL_Y = -7
MUSE_NATIVE_BACKGROUND = "#000000"

DISPLAY_MODES = ("native", "independent", "screen-mirror")
WAITING_MESSAGES = {
    "muse_missing": "Muse display is not connected; waiting for the 320x240 monitor.",
    "pet_hidden": "Codex pet is hidden. Use /pet or Wake Pet in Codex.",
    "codex_not_running": "Codex pet window was not found. Start Codex and use Wake Pet.",
    "relocating": "Moving the native Codex pet to the Muse display.",
}

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
SW_RESTORE = 9
KEYEVENTF_KEYUP = 0x0002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TH32CS_SNAPPROCESS = 0x00000002
SPI_GETCLIENTAREAANIMATION = 0x1042
SW_SHOWNOACTIVATE = 4
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_NOOWNERZORDER = 0x0200
SWP_ASYNCWINDOWPOS = 0x4000
NATIVE_MOVE_FLAGS = SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS
BACKGROUND_RAISE_FLAGS = SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_NOOWNERZORDER
BACKGROUND_POSITION_FLAGS = SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_EX_TOPMOST = 0x00000008
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOP = 0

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
        self.action_sent_callback: Any = None
        self.dictation_state_callback: Any = None
        self.action_queue: queue.Queue[tuple[int, CodexAction]] = queue.Queue()
        self.ready = threading.Event()
        self.thread: threading.Thread | None = None
        self.thread_id = 0
        self.start_error: Exception | None = None
        self.active = False
        self.dictation_shortcut_down = False
        self.dictation_started_at = 0.0

    def set_action_sent_callback(self, callback: Any) -> None:
        self.action_sent_callback = callback

    def set_dictation_state_callback(self, callback: Any) -> None:
        self.dictation_state_callback = callback

    def notify_action_sent(self, action: CodexAction) -> None:
        if not self.action_sent_callback:
            return
        try:
            self.action_sent_callback(action)
        except Exception as error:
            print(f"Muse action callback failed: {error}", flush=True)

    def notify_dictation_state(self, active: bool) -> None:
        if not self.dictation_state_callback:
            return
        try:
            self.dictation_state_callback(active)
        except Exception as error:
            print(f"Muse dictation callback failed: {error}", flush=True)

    def start(self, root: tk.Tk, action_callback: Any) -> None:
        self.begin_start(root, action_callback)
        if os.name != "nt":
            return
        if not self.ready.wait(timeout=3.0):
            raise TimeoutError("Windows did not start the Muse hotkey service")
        self.complete_start()

    def begin_start(self, root: tk.Tk, action_callback: Any) -> None:
        """Begin registration without blocking Tk's rendering event loop."""
        if self.is_running():
            return
        if self.thread and self.thread.is_alive():
            return
        self.root = root
        self.action_callback = action_callback
        self.ready = threading.Event()
        self.start_error = None
        self.thread_id = 0
        self.registered_ids.clear()
        self.active = False
        if os.name != "nt":
            print("Muse action hotkeys are only available on Windows")
            self.active = True
            return
        self.thread = threading.Thread(target=self._message_loop, name="codex-muse-hotkeys", daemon=True)
        self.thread.start()

    def complete_start(self) -> bool | None:
        """Return None while registration is pending, or finish it without waiting."""
        if self.is_running():
            return True
        if not self.ready.is_set():
            return None
        if self.start_error:
            raise self.start_error
        self.active = True
        print("Muse controls ready: F13 through F20")
        return True

    def is_running(self) -> bool:
        if os.name != "nt":
            return self.active
        return bool(
            self.active
            and self.thread
            and self.thread.is_alive()
            and self.ready.is_set()
            and self.start_error is None
            and len(self.registered_ids) == len(CODEX_ACTIONS)
        )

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
            self.notify_dictation_state(False)
        if os.name == "nt" and self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.0)
        if self.thread and not self.thread.is_alive():
            self.thread = None
        self.thread_id = 0
        self.active = False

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
        # Open the microphone immediately. Media control can take up to a few
        # seconds to publish its PAUSED state on Windows 10, so it must never
        # sit in front of the latency-sensitive PTT key-down.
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
        self.notify_dictation_state(True)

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
            self.notify_dictation_state(False)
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
            self.root.after(40, lambda: self.send_action_shortcut(action))
            return

        self.send_action_shortcut(action)

    def send_action_shortcut(self, action: CodexAction) -> bool:
        if not self.send_shortcut(action):
            return False
        self.notify_action_sent(action)
        return True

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


class HotkeyRetryController:
    """Keep optional Muse controls alive without making display rendering fail."""

    def __init__(
        self,
        hotkeys: WindowsCodexHotkeys,
        retry_seconds: float = HOTKEY_RETRY_SECONDS,
    ):
        self.hotkeys = hotkeys
        self.retry_seconds = retry_seconds
        self.ready = False
        self.starting = False
        self.started_at = 0.0
        self.next_retry_at = 0.0

    def poll(self, root: tk.Tk, action_callback: Any, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if self.ready and self.hotkeys.is_running():
            self.hotkeys.poll()
            return True

        if self.ready:
            print("Muse controls stopped; retrying registration", flush=True)
            self.hotkeys.close()
            self.ready = False
            self.next_retry_at = now

        if self.starting:
            try:
                completed = self.hotkeys.complete_start()
                if completed:
                    self.starting = False
                    self.ready = True
                    self.next_retry_at = 0.0
                    self.hotkeys.poll()
                    return True
                if now - self.started_at < 3.0:
                    return False
                raise TimeoutError("Windows did not start the Muse hotkey service")
            except Exception as error:
                self._record_failure(error, now)
                return False

        if now < self.next_retry_at:
            return False

        try:
            self.hotkeys.begin_start(root, action_callback)
            self.starting = True
            self.started_at = now
        except Exception as error:
            self._record_failure(error, now)
        return False

    def _record_failure(self, error: Exception, now: float) -> None:
        self.hotkeys.close()
        self.ready = False
        self.starting = False
        self.next_retry_at = now + self.retry_seconds
        print(
            f"Muse controls unavailable: {error}; display rendering continues",
            flush=True,
        )

    def close(self) -> None:
        self.hotkeys.close()
        self.ready = False
        self.starting = False


@dataclass(frozen=True)
class Monitor:
    index: int
    name: str
    left: int
    top: int
    width: int
    height: int
    primary: bool


def current_process_session_id() -> int | None:
    """Return the Windows Terminal Services session hosting this process."""
    if os.name != "nt":
        return None
    session_id = ctypes.c_ulong()
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        process_id_to_session_id = kernel32.ProcessIdToSessionId
        process_id_to_session_id.argtypes = [ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
        process_id_to_session_id.restype = ctypes.c_bool
        if not process_id_to_session_id(os.getpid(), ctypes.byref(session_id)):
            return None
    except (AttributeError, OSError):
        return None
    return int(session_id.value)


def bridge_mutex_name(script_path: Path, session_id: int | None) -> str:
    """Build a checkout- and session-specific Windows mutex name."""
    normalized_path = os.path.normcase(str(script_path.expanduser().resolve()))
    path_hash = hashlib.sha256(normalized_path.encode("utf-8")).hexdigest()[:16]
    session_part = "unknown" if session_id is None else str(session_id)
    # Keep the original namespace as a stable cross-version lock. Renaming it
    # would allow an older bridge and ChatPET to control the same screen.
    return f"Local\\ChatGPETMuse-{session_part}-{path_hash}"


class BridgeInstanceMutex:
    """Prevent duplicate bridges from this checkout in the current session."""

    ERROR_ALREADY_EXISTS = 183

    def __init__(self, script_path: Path, session_id: int | None = None):
        self.session_id = current_process_session_id() if session_id is None else session_id
        self.name = bridge_mutex_name(script_path, self.session_id)
        self.handle: int | None = None

    def acquire(self) -> None:
        if os.name != "nt":
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_mutex = kernel32.CreateMutexW
        create_mutex.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        create_mutex.restype = ctypes.c_void_p
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [ctypes.c_void_p]
        close_handle.restype = ctypes.c_bool

        ctypes.set_last_error(0)
        handle = create_mutex(None, False, self.name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == self.ERROR_ALREADY_EXISTS:
            close_handle(handle)
            raise RuntimeError(
                "ChatPET bridge is already running from this checkout "
                f"in Windows session {self.session_id}"
            )
        self.handle = int(handle)

    def close(self) -> None:
        if os.name == "nt" and self.handle:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            close_handle = kernel32.CloseHandle
            close_handle.argtypes = [ctypes.c_void_p]
            close_handle.restype = ctypes.c_bool
            close_handle(self.handle)
        self.handle = None

    def __enter__(self) -> BridgeInstanceMutex:
        self.acquire()
        return self

    def __exit__(self, _type: Any, _value: Any, _traceback: Any) -> None:
        self.close()


def default_bridge_status_path() -> Path:
    return Path(__file__).resolve().with_name("bridge-status.json")


def windows_animations_enabled() -> bool | None:
    """Return the Windows client-area animation preference when available."""
    if os.name != "nt":
        return None
    enabled = ctypes.c_int()
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        system_parameters_info = user32.SystemParametersInfoW
        system_parameters_info.argtypes = [
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_uint,
        ]
        system_parameters_info.restype = ctypes.c_bool
        if not system_parameters_info(
            SPI_GETCLIENTAREAANIMATION,
            0,
            ctypes.byref(enabled),
            0,
        ):
            return None
    except (AttributeError, OSError):
        return None
    return bool(enabled.value)


class BridgeStatus:
    """Publish a small atomic health snapshot for launchers and diagnostics."""

    def __init__(self, path: Path | None = None, display_mode: str = "native"):
        if display_mode not in DISPLAY_MODES:
            raise ValueError(f"Unsupported display mode: {display_mode}")
        self.path = (path or default_bridge_status_path()).expanduser().resolve()
        self.pid = os.getpid()
        self.session_id = current_process_session_id()
        self.display_mode = display_mode
        self.animations_enabled = windows_animations_enabled()
        self.state = "waiting"
        self.monitor: Monitor | None = None
        self.window_mapped = False
        self.frame_count = 0
        self.last_frame_at: float | None = None
        self.waiting_reason: str | None = None
        self.native_overlay: dict[str, Any] | None = None
        self.output_ready = False
        self.error: str | None = None
        self._lock = threading.Lock()
        self._write_error_reported = False

    @staticmethod
    def _monitor_payload(monitor: Monitor | None) -> dict[str, Any] | None:
        if monitor is None:
            return None
        return {
            "index": monitor.index,
            "name": monitor.name,
            "left": monitor.left,
            "top": monitor.top,
            "width": monitor.width,
            "height": monitor.height,
            "primary": monitor.primary,
        }

    def publish(
        self,
        state: str,
        monitor: Monitor | None,
        window_mapped: bool,
        frame_count: int,
        last_frame_at: float | None = None,
        error: str | None = None,
        *,
        waiting_reason: str | None = None,
        native_overlay: dict[str, Any] | None = None,
        output_ready: bool | None = None,
    ) -> bool:
        if state not in {"waiting", "ready", "error"}:
            raise ValueError(f"Unsupported bridge state: {state}")
        if waiting_reason is not None and waiting_reason not in WAITING_MESSAGES:
            raise ValueError(f"Unsupported waiting reason: {waiting_reason}")
        with self._lock:
            self.animations_enabled = windows_animations_enabled()
            self.state = state
            self.monitor = monitor
            self.window_mapped = bool(window_mapped)
            self.frame_count = max(0, int(frame_count))
            self.last_frame_at = last_frame_at
            self.waiting_reason = waiting_reason if state == "waiting" else None
            self.native_overlay = dict(native_overlay) if native_overlay else None
            self.output_ready = state == "ready" if output_ready is None else bool(output_ready)
            self.error = error
            updated_at_unix = time.time()
            payload = {
                "schema_version": 2,
                "pid": self.pid,
                "session_id": self.session_id,
                "display_mode": self.display_mode,
                "state": self.state,
                "monitor": self._monitor_payload(self.monitor),
                "window_mapped": self.window_mapped,
                "frame_count": self.frame_count,
                "last_frame_at": self.last_frame_at,
                "waiting_reason": self.waiting_reason,
                "native_overlay": self.native_overlay,
                "output_ready": self.output_ready,
                "animations_enabled": self.animations_enabled,
                "updated_at": time.strftime(
                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime(updated_at_unix)
                ),
                "updated_at_unix": updated_at_unix,
                "error": self.error,
                "message": self.error or WAITING_MESSAGES.get(self.waiting_reason),
            }
            temporary = self.path.with_name(
                f".{self.path.name}.{self.pid}.{threading.get_ident()}.tmp"
            )
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                # PowerShell diagnostics may briefly hold the previous JSON
                # without FILE_SHARE_DELETE. Retry the atomic swap instead of
                # reporting a false bridge failure during that short read.
                for attempt in range(5):
                    try:
                        os.replace(temporary, self.path)
                        break
                    except PermissionError:
                        if attempt == 4:
                            raise
                        time.sleep(0.02)
                self._write_error_reported = False
                return True
            except OSError as status_error:
                if not self._write_error_reported:
                    print(
                        f"Bridge status could not be written: {status_error}",
                        file=sys.stderr,
                        flush=True,
                    )
                    self._write_error_reported = True
                return False
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def publish_error(self, error: Exception | str) -> bool:
        return self.publish(
            "error",
            self.monitor,
            self.window_mapped,
            self.frame_count,
            self.last_frame_at,
            str(error),
            native_overlay=self.native_overlay,
            output_ready=False,
        )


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


class ProcessEntry32(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


@dataclass(frozen=True)
class NativeWindowInfo:
    hwnd: int
    pid: int
    title: str
    class_name: str
    process_path: str | None
    rect: tuple[int, int, int, int]
    visible: bool
    iconic: bool
    style: int
    ex_style: int

    def payload(self, on_muse: bool) -> dict[str, Any]:
        left, top, right, bottom = self.rect
        return {
            "hwnd": self.hwnd,
            "pid": self.pid,
            "title": self.title,
            "class_name": self.class_name,
            "process_path": self.process_path,
            "visible": self.visible,
            "iconic": self.iconic,
            "rect": {
                "left": left,
                "top": top,
                "right": right,
                "bottom": bottom,
                "width": max(0, right - left),
                "height": max(0, bottom - top),
            },
            "on_muse": on_muse,
        }


def rect_intersection_area(
    rect: tuple[int, int, int, int],
    monitor: Monitor,
) -> int:
    left, top, right, bottom = rect
    intersection_width = max(
        0,
        min(right, monitor.left + monitor.width) - max(left, monitor.left),
    )
    intersection_height = max(
        0,
        min(bottom, monitor.top + monitor.height) - max(top, monitor.top),
    )
    return intersection_width * intersection_height


def rect_is_contained_by_monitor(
    rect: tuple[int, int, int, int],
    monitor: Monitor,
    tolerance: int = 2,
) -> bool:
    left, top, right, bottom = rect
    return (
        right > left
        and bottom > top
        and left >= monitor.left - tolerance
        and top >= monitor.top - tolerance
        and right <= monitor.left + monitor.width + tolerance
        and bottom <= monitor.top + monitor.height + tolerance
    )


def choose_native_overlay_position(
    rect: tuple[int, int, int, int],
    target: Monitor,
    monitors: list[Monitor],
) -> tuple[int, int]:
    """Place an existing window on the Muse while avoiding every other screen."""
    left, top, right, bottom = rect
    width = max(1, right - left)
    height = max(1, bottom - top)
    target_right = target.left + target.width
    target_bottom = target.top + target.height
    candidates = {
        (target.left, target.top),
        (target_right - width, target.top),
        (target.left, target_bottom - height),
        (target_right - width, target_bottom - height),
        (
            target.left + (target.width - width) // 2,
            target.top + (target.height - height) // 2,
        ),
    }

    def score(position: tuple[int, int]) -> tuple[int, int, int]:
        x, y = position
        candidate_rect = (x, y, x + width, y + height)
        target_overlap = rect_intersection_area(candidate_rect, target)
        other_overlap = sum(
            rect_intersection_area(candidate_rect, monitor)
            for monitor in monitors
            if monitor.name != target.name
        )
        distance = abs(x - target.left) + abs(y - target.top)
        return target_overlap, -other_overlap, -distance

    return max(candidates, key=score)


def native_mascot_size(width: int | float) -> tuple[int, int]:
    """Return Codex's native mascot layout size for a configured width."""
    safe_width = max(
        NATIVE_PET_MIN_WIDTH,
        min(NATIVE_PET_MAX_WIDTH, round(width)),
    )
    return safe_width, math.ceil(safe_width * SPRITE_HEIGHT / SPRITE_WIDTH)


def native_center_anchor(target: Monitor, pet_width: int | float) -> tuple[int, int]:
    """Return the raised optical mascot anchor relative to the Muse monitor."""
    width, height = native_mascot_size(pet_width)
    vertical_raise = max(
        0,
        round(target.height * NATIVE_PET_RAISE_RATIO) - NATIVE_PET_LOWER_FINE_TUNE_PX,
    )
    return (
        (target.width - width) // 2 + NATIVE_CENTER_OPTICAL_X,
        max(
            0,
            (target.height - height) // 2
            + NATIVE_CENTER_OPTICAL_Y
            - vertical_raise,
        ),
    )


def read_codex_native_anchor(
    state_path: Path,
    target: Monitor,
) -> tuple[int, int] | None:
    """Read Codex's persisted mascot anchor relative to a display resolution."""
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None

    bounds = payload.get("electron-avatar-overlay-bounds")
    if not isinstance(bounds, dict):
        atoms = payload.get("electron-persisted-atom-state")
        if isinstance(atoms, dict):
            bounds = atoms.get("electron-avatar-overlay-bounds")
    if not isinstance(bounds, dict):
        return None

    resolution_key = f"{target.width}x{target.height}"
    by_resolution = bounds.get("byResolution")
    candidate = (
        by_resolution.get(resolution_key)
        if isinstance(by_resolution, dict)
        else None
    )
    if not isinstance(candidate, dict):
        display_bounds = bounds.get("displayBounds")
        if (
            isinstance(display_bounds, dict)
            and display_bounds.get("width") == target.width
            and display_bounds.get("height") == target.height
        ):
            candidate = bounds
    if not isinstance(candidate, dict):
        return None

    display_bounds = candidate.get("displayBounds")
    if not isinstance(display_bounds, dict):
        return None
    values = (
        candidate.get("x"),
        candidate.get("y"),
        display_bounds.get("x"),
        display_bounds.get("y"),
        display_bounds.get("width"),
        display_bounds.get("height"),
    )
    if any(not isinstance(value, (int, float)) or isinstance(value, bool) for value in values):
        return None
    x, y, display_x, display_y, display_width, display_height = values
    if round(display_width) != target.width or round(display_height) != target.height:
        return None
    return round(x - display_x), round(y - display_y)


def is_codex_native_overlay(window: NativeWindowInfo) -> bool:
    executable = (window.process_path or "").replace("\\", "/").rsplit("/", 1)[-1]
    has_main_frame = (
        window.style & (WS_CAPTION | WS_THICKFRAME)
    ) == (WS_CAPTION | WS_THICKFRAME)
    has_main_controls = bool(window.style & (WS_MINIMIZEBOX | WS_MAXIMIZEBOX))
    main_window_like = bool(window.ex_style & WS_EX_APPWINDOW) or (
        has_main_frame and has_main_controls
    )
    return (
        window.title == CODEX_OVERLAY_TITLE
        and window.class_name.startswith("Chrome_WidgetWin")
        and executable.casefold() == NATIVE_OVERLAY_PROCESS.casefold()
        and not main_window_like
    )


def background_insert_after(window: NativeWindowInfo) -> int:
    """Keep a normal background below both topmost and non-topmost pet HWNDs."""
    return HWND_TOP if window.ex_style & WS_EX_TOPMOST else window.hwnd


class Win32NativeOverlayApi:
    """Small injectable Win32 facade for the native Codex pet window."""

    @staticmethod
    def _window_text(hwnd: int) -> str:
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

    @staticmethod
    def _process_path(pid: int) -> str | None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_process = kernel32.OpenProcess
        open_process.argtypes = [ctypes.c_ulong, ctypes.c_bool, ctypes.c_ulong]
        open_process.restype = ctypes.c_void_p
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [ctypes.c_void_p]
        close_handle.restype = ctypes.c_bool
        query_path = kernel32.QueryFullProcessImageNameW
        query_path.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_ulong),
        ]
        query_path.restype = ctypes.c_bool

        handle = open_process(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            value = ctypes.create_unicode_buffer(32768)
            length = ctypes.c_ulong(len(value))
            if not query_path(handle, 0, value, ctypes.byref(length)):
                return None
            return value.value
        finally:
            close_handle(handle)

    def enumerate_windows(self) -> list[NativeWindowInfo]:
        if os.name != "nt":
            return []
        user32 = ctypes.windll.user32
        get_window_long = user32.GetWindowLongPtrW
        get_window_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_window_long.restype = ctypes.c_ssize_t
        get_window_pid = user32.GetWindowThreadProcessId
        get_window_pid.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        get_window_pid.restype = ctypes.c_ulong
        matches: list[NativeWindowInfo] = []
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)

        def callback(hwnd: int, _data: int) -> bool:
            title = self._window_text(hwnd)
            if title != CODEX_OVERLAY_TITLE:
                return True
            class_name = self._window_class(hwnd)
            if not class_name.startswith("Chrome_WidgetWin"):
                return True
            rect = Rect()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            pid = ctypes.c_ulong()
            get_window_pid(hwnd, ctypes.byref(pid))
            window = NativeWindowInfo(
                hwnd=int(hwnd),
                pid=int(pid.value),
                title=title,
                class_name=class_name,
                process_path=self._process_path(int(pid.value)),
                rect=(rect.left, rect.top, rect.right, rect.bottom),
                visible=bool(user32.IsWindowVisible(hwnd)),
                iconic=bool(user32.IsIconic(hwnd)),
                style=int(get_window_long(hwnd, GWL_STYLE)),
                ex_style=int(get_window_long(hwnd, GWL_EXSTYLE)),
            )
            if is_codex_native_overlay(window):
                matches.append(window)
            return True

        callback_ref = callback_type(callback)
        if not user32.EnumWindows(callback_ref, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        return matches

    @staticmethod
    def codex_is_running() -> bool:
        """Return whether any ChatGPT.exe process exists, even without a pet HWND."""
        if os.name != "nt":
            return False
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_snapshot = kernel32.CreateToolhelp32Snapshot
        create_snapshot.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
        create_snapshot.restype = ctypes.c_void_p
        process_first = kernel32.Process32FirstW
        process_first.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessEntry32)]
        process_first.restype = ctypes.c_bool
        process_next = kernel32.Process32NextW
        process_next.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessEntry32)]
        process_next.restype = ctypes.c_bool
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [ctypes.c_void_p]
        close_handle.restype = ctypes.c_bool

        snapshot = create_snapshot(TH32CS_SNAPPROCESS, 0)
        if snapshot == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = ProcessEntry32()
            entry.dwSize = ctypes.sizeof(entry)
            if not process_first(snapshot, ctypes.byref(entry)):
                error = ctypes.get_last_error()
                if error == 18:  # ERROR_NO_MORE_FILES: the snapshot is simply empty.
                    return False
                raise ctypes.WinError(error)
            while True:
                if entry.szExeFile.casefold() == NATIVE_OVERLAY_PROCESS.casefold():
                    return True
                if not process_next(snapshot, ctypes.byref(entry)):
                    error = ctypes.get_last_error()
                    if error == 18:  # ERROR_NO_MORE_FILES
                        return False
                    raise ctypes.WinError(error)
        finally:
            close_handle(snapshot)

    @staticmethod
    def move_window(hwnd: int, x: int, y: int) -> bool:
        if os.name != "nt":
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_window_pos = user32.SetWindowPos
        set_window_pos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        set_window_pos.restype = ctypes.c_bool
        ctypes.set_last_error(0)
        moved = set_window_pos(
            hwnd,
            None,
            x,
            y,
            0,
            0,
            NATIVE_MOVE_FLAGS,
        )
        if not moved and user32.IsWindow(hwnd):
            raise ctypes.WinError(ctypes.get_last_error())
        return bool(moved)


class Win32BackgroundWindowApi:
    """Map and raise the stabilized Tk Muse background without activation."""

    @staticmethod
    def _root_hwnd(root: Any) -> int | None:
        if os.name != "nt" or not hasattr(root, "wm_frame"):
            return None
        raw_hwnd = root.wm_frame()
        try:
            return int(str(raw_hwnd), 0)
        except (TypeError, ValueError):
            return None

    def stabilize(self, root: Any) -> bool:
        """Materialize Tk's final wrapper, then make all later shows non-activating."""
        update_idletasks = getattr(root, "update_idletasks", None)
        if (
            os.name != "nt"
            or not callable(update_idletasks)
            or not hasattr(root, "wm_frame")
        ):
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        get_foreground_window = user32.GetForegroundWindow
        get_foreground_window.argtypes = []
        get_foreground_window.restype = ctypes.c_void_p
        set_foreground_window = user32.SetForegroundWindow
        set_foreground_window.argtypes = [ctypes.c_void_p]
        set_foreground_window.restype = ctypes.c_bool
        is_window = user32.IsWindow
        is_window.argtypes = [ctypes.c_void_p]
        is_window.restype = ctypes.c_bool
        previous_foreground = int(get_foreground_window() or 0)
        try:
            # Tk creates its definitive outer HWND only on its first update.
            update_idletasks()
            return self.disable_activation(root)
        finally:
            current_foreground = int(get_foreground_window() or 0)
            if (
                previous_foreground
                and current_foreground != previous_foreground
                and is_window(previous_foreground)
            ):
                # The first hidden Tk update can transiently activate its new
                # wrapper. Restore the exact prior window synchronously; the
                # final wrapper now carries WS_EX_NOACTIVATE permanently.
                set_foreground_window(previous_foreground)

    def disable_activation(self, root: Any) -> bool:
        hwnd = self._root_hwnd(root)
        if hwnd is None:
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        get_window_long = user32.GetWindowLongPtrW
        get_window_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_window_long.restype = ctypes.c_ssize_t
        set_window_long = user32.SetWindowLongPtrW
        set_window_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_window_long.restype = ctypes.c_ssize_t

        ctypes.set_last_error(0)
        ex_style = int(get_window_long(hwnd, GWL_EXSTYLE))
        error = ctypes.get_last_error()
        if ex_style == 0 and error:
            raise ctypes.WinError(error)
        if ex_style & WS_EX_NOACTIVATE:
            return True
        ctypes.set_last_error(0)
        previous = set_window_long(hwnd, GWL_EXSTYLE, ex_style | WS_EX_NOACTIVATE)
        error = ctypes.get_last_error()
        if previous == 0 and error:
            raise ctypes.WinError(error)
        return True

    def show_without_activation(
        self,
        root: Any,
        x: int,
        y: int,
        width: int,
        height: int,
    ) -> bool:
        if not self.disable_activation(root):
            return False
        hwnd = self._root_hwnd(root)
        if hwnd is None:
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_window_pos = user32.SetWindowPos
        set_window_pos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        set_window_pos.restype = ctypes.c_bool
        show_window = user32.ShowWindow
        show_window.argtypes = [ctypes.c_void_p, ctypes.c_int]
        show_window.restype = ctypes.c_bool
        is_window_visible = user32.IsWindowVisible
        is_window_visible.argtypes = [ctypes.c_void_p]
        is_window_visible.restype = ctypes.c_bool
        ctypes.set_last_error(0)
        positioned = set_window_pos(
            hwnd,
            None,
            x,
            y,
            width,
            height,
            BACKGROUND_POSITION_FLAGS,
        )
        if not positioned:
            raise ctypes.WinError(ctypes.get_last_error())
        show_window(hwnd, SW_SHOWNOACTIVATE)
        return bool(is_window_visible(hwnd))

    def raise_without_activation(self, root: Any) -> bool:
        if not self.disable_activation(root):
            return False
        hwnd = self._root_hwnd(root)
        if hwnd is None:
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_window_pos = user32.SetWindowPos
        set_window_pos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        set_window_pos.restype = ctypes.c_bool
        ctypes.set_last_error(0)
        raised = set_window_pos(
            hwnd,
            HWND_TOP,
            0,
            0,
            0,
            0,
            BACKGROUND_RAISE_FLAGS,
        )
        if not raised:
            raise ctypes.WinError(ctypes.get_last_error())
        return True

    def place_behind(self, root: Any, window: NativeWindowInfo) -> bool:
        if not self.disable_activation(root):
            return False
        hwnd = self._root_hwnd(root)
        if hwnd is None:
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_window_pos = user32.SetWindowPos
        set_window_pos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        set_window_pos.restype = ctypes.c_bool
        ctypes.set_last_error(0)
        placed = set_window_pos(
            hwnd,
            background_insert_after(window),
            0,
            0,
            0,
            0,
            BACKGROUND_RAISE_FLAGS,
        )
        if not placed:
            raise ctypes.WinError(ctypes.get_last_error())
        return True


class CodexNativeOverlayController:
    """Relocate the one native Codex pet instead of rendering a second pet."""

    def __init__(
        self,
        api: Any | None = None,
        clock: Any | None = None,
        config_path: Path | None = None,
        global_state_path: Path | None = None,
    ):
        self.api = api or Win32NativeOverlayApi()
        self.clock = clock or time.monotonic
        codex_home = Path.home() / ".codex"
        self.config_path = config_path or codex_home / "config.toml"
        self.global_state_path = (
            global_state_path or codex_home / ".codex-global-state.json"
        )
        self.hwnd: int | None = None
        self.move_hwnd: int | None = None
        self.move_target: tuple[str, int, int, int, int] | None = None
        self.move_original_rect: tuple[int, int, int, int] | None = None
        self.move_started_at: float | None = None
        self.last_observed_size: tuple[int, int] | None = None
        self.last_progress_at: float | None = None
        self.move_succeeded = False
        self.reflow_observed = False
        self.reflow_timeout = False
        self.move_completed = False
        self.diagnostic: str | None = None
        self.center_hwnd: int | None = None
        self.center_target: tuple[str, int, int, int, int] | None = None
        self.center_started_at: float | None = None
        self.center_failed = False
        self.center_adjustment_attempted = False
        self.centered = False
        self.center_timeout = False
        self.center_diagnostic: str | None = None
        self.center_pet_size_px: int | None = None
        self.center_current_anchor: tuple[int, int] | None = None
        self.center_target_anchor: tuple[int, int] | None = None

    @staticmethod
    def _target_key(target: Monitor) -> tuple[str, int, int, int, int]:
        return target.name, target.left, target.top, target.width, target.height

    def reset_move_diagnostics(self) -> None:
        self.move_hwnd = None
        self.move_target = None
        self.move_original_rect = None
        self.move_started_at = None
        self.last_observed_size = None
        self.last_progress_at = None
        self.move_succeeded = False
        self.reflow_observed = False
        self.reflow_timeout = False
        self.move_completed = False
        self.diagnostic = None

    def reset_centering_diagnostics(self) -> None:
        self.center_hwnd = None
        self.center_target = None
        self.center_started_at = None
        self.center_failed = False
        self.center_adjustment_attempted = False
        self.centered = False
        self.center_timeout = False
        self.center_diagnostic = None
        self.center_pet_size_px = None
        self.center_current_anchor = None
        self.center_target_anchor = None

    def diagnostic_payload(self) -> dict[str, Any]:
        return {
            "move_succeeded": self.move_succeeded,
            "reflow_observed": self.reflow_observed,
            "reflow_timeout": self.reflow_timeout,
            "diagnostic": self.diagnostic,
            "pet_size_px": self.center_pet_size_px,
            "current_anchor": (
                None
                if self.center_current_anchor is None
                else {
                    "x": self.center_current_anchor[0],
                    "y": self.center_current_anchor[1],
                }
            ),
            "target_anchor": (
                None
                if self.center_target_anchor is None
                else {
                    "x": self.center_target_anchor[0],
                    "y": self.center_target_anchor[1],
                }
            ),
            "centering_attempted": self.center_adjustment_attempted,
            "centering_complete": self.centered,
            "centering_timeout": self.center_timeout,
            "centering_diagnostic": self.center_diagnostic,
            "layout_profile": "raised_for_activity_tray",
            "vertical_raise_px": (
                None
                if self.center_target is None
                else max(
                    0,
                    round(self.center_target[4] * NATIVE_PET_RAISE_RATIO)
                    - NATIVE_PET_LOWER_FINE_TUNE_PX,
                )
            ),
        }

    @staticmethod
    def _anchors_match(
        current: tuple[int, int],
        target: tuple[int, int],
    ) -> bool:
        return (
            abs(current[0] - target[0]) <= NATIVE_CENTER_TOLERANCE_PX
            and abs(current[1] - target[1]) <= NATIVE_CENTER_TOLERANCE_PX
        )

    def _ensure_center_key(self, window: NativeWindowInfo, target: Monitor) -> None:
        target_key = self._target_key(target)
        if self.center_hwnd == window.hwnd and self.center_target == target_key:
            return
        self.reset_centering_diagnostics()
        self.center_hwnd = window.hwnd
        self.center_target = target_key

    def _poll_centering(
        self,
        window: NativeWindowInfo,
        target: Monitor,
        allow_start: bool,
    ) -> bool:
        """Nudge Codex's own anchor and return whether its reflow is pending."""
        self._ensure_center_key(window, target)
        _avatar_id, pet_width = read_codex_desktop_settings(self.config_path)
        current_anchor = read_codex_native_anchor(self.global_state_path, target)
        target_anchor = native_center_anchor(target, pet_width)
        self.center_pet_size_px = pet_width
        self.center_current_anchor = current_anchor
        self.center_target_anchor = target_anchor

        if current_anchor is None:
            self.centered = False
            if self.center_started_at is not None:
                if self.clock() - self.center_started_at < NATIVE_CENTER_TIMEOUT_SECONDS:
                    return True
                self.center_started_at = None
                self.center_failed = True
                self.center_timeout = True
            self.center_diagnostic = (
                "Codex has not persisted a 320x240 pet anchor yet; "
                "native placement remains active."
            )
            return False
        if self._anchors_match(current_anchor, target_anchor):
            self.center_started_at = None
            self.center_failed = False
            self.centered = True
            self.center_timeout = False
            self.center_diagnostic = None
            return False

        self.centered = False
        if self.center_started_at is not None:
            if self.clock() - self.center_started_at < NATIVE_CENTER_TIMEOUT_SECONDS:
                return True
            self.center_started_at = None
            self.center_failed = True
            self.center_timeout = True
            self.center_diagnostic = (
                "Codex accepted the native centering nudge but did not persist "
                "the requested Muse anchor."
            )
            return False
        if self.center_failed or not allow_start:
            return False

        delta_x = target_anchor[0] - current_anchor[0]
        delta_y = target_anchor[1] - current_anchor[1]
        moved = self.api.move_window(
            window.hwnd,
            window.rect[0] + delta_x,
            window.rect[1] + delta_y,
        )
        self.center_adjustment_attempted = True
        if not moved:
            self.center_failed = True
            self.center_diagnostic = "Windows rejected the native pet centering nudge."
            return False
        self.center_started_at = self.clock()
        self.center_timeout = False
        self.center_diagnostic = None
        return True

    def _observe_pending_move(self, window: NativeWindowInfo, target: Monitor) -> None:
        if (
            not self.move_succeeded
            or self.move_hwnd != window.hwnd
            or self.move_target != self._target_key(target)
            or self.move_original_rect is None
            or self.move_started_at is None
            or self.last_observed_size is None
            or self.last_progress_at is None
        ):
            return
        original = self.move_original_rect
        original_size = (original[2] - original[0], original[3] - original[1])
        current_size = (
            window.rect[2] - window.rect[0],
            window.rect[3] - window.rect[1],
        )
        now = self.clock()
        if current_size != self.last_observed_size:
            self.reflow_observed = True
            self.last_observed_size = current_size
            self.last_progress_at = now
            self.reflow_timeout = False
            self.diagnostic = None
        if now - self.last_progress_at < NATIVE_REFLOW_TIMEOUT_SECONDS:
            return
        self.reflow_timeout = True
        if (
            not self.reflow_observed
            and (original_size[0] > target.width or original_size[1] > target.height)
        ):
            self.diagnostic = (
                "Codex did not adapt the native pet to 320x240; "
                "this Codex build may still be using its legacy pet layout."
            )
        elif self.reflow_observed:
            self.diagnostic = (
                "Codex started adapting the native pet, but the window did not "
                "finish fitting the 320x240 Muse display."
            )
        else:
            self.diagnostic = (
                "Windows accepted the native pet move, but the window did not "
                "reach the Muse display."
            )

    def locate(self) -> tuple[NativeWindowInfo | None, bool]:
        candidates = self.api.enumerate_windows()
        if not candidates:
            self.hwnd = None
            return None, False

        visible = [window for window in candidates if window.visible and not window.iconic]
        if len(visible) > 1:
            self.hwnd = None
            return None, True
        if len(visible) == 1:
            self.hwnd = visible[0].hwnd
            return visible[0], False

        if self.hwnd is not None:
            current = next((window for window in candidates if window.hwnd == self.hwnd), None)
            if current is not None:
                return current, False

        # Tuck Away leaves one strict Codex overlay HWND present but invisible.
        candidate = max(
            candidates,
            key=lambda window: (
                (window.rect[2] - window.rect[0]) * (window.rect[3] - window.rect[1]),
                window.hwnd,
            ),
        )
        self.hwnd = candidate.hwnd
        # Hidden remnants are harmless: none may be moved or shown. If one
        # wakes, it becomes the unique visible candidate on the next poll.
        return candidate, False

    def poll(
        self,
        target: Monitor,
        monitors: list[Monitor],
    ) -> tuple[NativeWindowInfo | None, str | None]:
        window, ambiguous = self.locate()
        if ambiguous:
            self.reset_move_diagnostics()
            self.reset_centering_diagnostics()
            return window, "relocating"
        if window is None:
            self.reset_move_diagnostics()
            self.reset_centering_diagnostics()
            return (
                None,
                "pet_hidden" if self.api.codex_is_running() else "codex_not_running",
            )
        if not window.visible or window.iconic:
            self.reset_move_diagnostics()
            self.reset_centering_diagnostics()
            return window, "pet_hidden"

        # A native drag briefly shifts the full overlay window while Codex
        # converts that shift into its persisted internal mascot anchor. Do not
        # race that short reflow with the ordinary whole-window placement.
        center_was_pending = self.center_started_at is not None
        if center_was_pending:
            if self._poll_centering(window, target, allow_start=False):
                return window, "relocating"
            if self.centered and not rect_is_contained_by_monitor(window.rect, target):
                return window, "relocating"

        if rect_is_contained_by_monitor(window.rect, target):
            if (
                self.move_succeeded
                and self.move_hwnd == window.hwnd
                and self.move_target == self._target_key(target)
            ):
                self.reflow_observed = True
                self.reflow_timeout = False
                self.move_completed = True
                self.diagnostic = None
            else:
                self.reset_move_diagnostics()
            if self._poll_centering(window, target, allow_start=True):
                return window, "relocating"
            return window, None

        # First bring the native surface onto the Muse. Codex then persists the
        # 320x240 layout which the centering pass above can adjust once it is
        # stable and fully contained.
        self.reset_centering_diagnostics()
        if self.move_completed:
            self.reset_move_diagnostics()
        move_key_changed = (
            self.move_hwnd != window.hwnd
            or self.move_target != self._target_key(target)
        )
        if move_key_changed:
            self.reset_move_diagnostics()
        self._observe_pending_move(window, target)

        x, y = choose_native_overlay_position(window.rect, target, monitors)
        moved = self.api.move_window(window.hwnd, x, y)
        if moved and not self.move_succeeded:
            started_at = self.clock()
            self.move_hwnd = window.hwnd
            self.move_target = self._target_key(target)
            self.move_original_rect = window.rect
            self.move_started_at = started_at
            self.last_observed_size = (
                window.rect[2] - window.rect[0],
                window.rect[3] - window.rect[1],
            )
            self.last_progress_at = started_at
            self.move_succeeded = True
        elif not moved:
            self.hwnd = None
            self.reset_move_diagnostics()
        return window, "relocating"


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
        return None, NATIVE_PET_DEFAULT_WIDTH

    desktop = config.get("desktop")
    if not isinstance(desktop, dict):
        return None, NATIVE_PET_DEFAULT_WIDTH
    avatar_id = desktop.get("selected-avatar-id")
    if not isinstance(avatar_id, str) or not avatar_id.strip():
        avatar_id = None
    pet_size = desktop.get(
        "avatar-overlay-mascot-width-px",
        NATIVE_PET_DEFAULT_WIDTH,
    )
    if not isinstance(pet_size, (int, float)):
        pet_size = NATIVE_PET_DEFAULT_WIDTH
    return avatar_id, max(
        NATIVE_PET_MIN_WIDTH,
        min(NATIVE_PET_MAX_WIDTH, round(pet_size)),
    )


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
    """Reconstruct a legacy frame from Codex's currently visible pet window."""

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
            (
                monitor
                for monitor in monitors
                if monitor.name == preferred_name
                and not monitor.primary
                and (monitor.width, monitor.height)
                == (MUSE_DISPLAY_WIDTH, MUSE_DISPLAY_HEIGHT)
            ),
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


def default_codex_realtime_log_roots() -> tuple[Path, ...]:
    """Return every Codex Desktop log location used by current Windows builds."""
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    candidates = [local_app_data / "Codex" / "Logs"]
    packages = local_app_data / "Packages"
    try:
        candidates.extend(
            package / "LocalCache" / "Local" / "Codex" / "Logs"
            for package in packages.glob("OpenAI.Codex_*")
            if package.is_dir()
        )
    except OSError:
        pass

    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return tuple(unique)


class CodexRealtimeState:
    """Follow Codex Desktop's realtime start/stop events without private IPC."""

    def __init__(self, logs_root: Path | None = None):
        self.roots = (logs_root.expanduser(),) if logs_root else default_codex_realtime_log_roots()
        self.path: Path | None = None
        self.process_key: str | None = None
        self.process_id: int | None = None
        self.offset = 0
        self.partial = b""
        self.active = False
        self.confirmed = False
        self.provisional_until = 0.0
        self.next_scan_at = 0.0

    @staticmethod
    def _process_key(path: Path) -> str:
        return re.sub(r"-\d+\.log$", "", path.name)

    @staticmethod
    def _process_id(path: Path) -> int | None:
        match = re.search(r"-(\d+)-t0-i\d+-", path.name)
        return int(match.group(1)) if match else None

    @staticmethod
    def _rotation_index(path: Path) -> int:
        match = re.search(r"-(\d+)\.log$", path.name)
        return int(match.group(1)) if match else -1

    @staticmethod
    def _process_is_running(process_id: int) -> bool:
        if os.name != "nt":
            return True
        process_query_limited_information = 0x1000
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        handle = kernel32.OpenProcess(
            process_query_limited_information,
            False,
            process_id,
        )
        if not handle:
            return False
        kernel32.CloseHandle(handle)
        return True

    def find_latest_log(self) -> Path | None:
        latest_path: Path | None = None
        latest_mtime = -1.0
        for root in self.roots:
            if not root.is_dir():
                continue
            try:
                paths = root.rglob("codex-desktop-*-t0-i*-*.log")
                for path in paths:
                    try:
                        mtime = path.stat().st_mtime
                    except OSError:
                        continue
                    if mtime > latest_mtime:
                        latest_path = path
                        latest_mtime = mtime
            except OSError:
                continue
        return latest_path

    def set_active(self, active: bool, confirmed: bool = True) -> None:
        self.active = active
        self.confirmed = confirmed if active else False
        if confirmed or not active:
            self.provisional_until = 0.0

    def note_action(self, action: CodexAction, now: float | None = None) -> None:
        """Show the orb before Codex has had time to log a successful F18 start."""
        if action.name != "Voice chat" or self.active:
            return
        now = time.monotonic() if now is None else now
        self.active = True
        self.confirmed = False
        self.provisional_until = now + 4.0

    def select_log(self, path: Path) -> None:
        if path == self.path:
            return
        process_key = self._process_key(path)
        new_process = self.process_key is None or process_key != self.process_key
        if new_process:
            self.set_active(False)
        self.path = path
        self.process_key = process_key
        self.process_id = self._process_id(path)
        self.partial = b""
        self.offset = 0

        # A realtime session can span a Desktop-log rotation. On the first
        # selection for a process, recover start/stop events from every earlier
        # rotation, then let read_appended_lines consume the current file.
        if new_process:
            current_rotation = self._rotation_index(path)
            try:
                siblings = [
                    candidate
                    for candidate in path.parent.glob("codex-desktop-*-t0-i*-*.log")
                    if candidate != path
                    and self._process_key(candidate) == process_key
                    and self._rotation_index(candidate) < current_rotation
                ]
            except OSError:
                siblings = []
            siblings.sort(key=self._rotation_index)
            for sibling in siblings:
                try:
                    with sibling.open("r", encoding="utf-8", errors="replace") as stream:
                        for line in stream:
                            self.consume_line(line)
                except OSError:
                    continue

    def consume_line(self, line: str) -> None:
        if "[AppServerConnection]" not in line:
            return
        successful_response = "errorCode=null" in line
        if (
            (
                "response_routed" in line
                and "method=thread/realtime/start" in line
                and successful_response
            )
            or "realtime_session_started" in line
        ):
            self.set_active(True)
            return
        if (
            (
                "response_routed" in line
                and "method=thread/realtime/stop" in line
                and successful_response
            )
            or "realtime_session_stopped" in line
            or "realtime_session_ended" in line
            or "realtime_session_closed" in line
            or "realtime_session_failed" in line
        ):
            self.set_active(False)

    def read_appended_lines(self) -> None:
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
        for raw_line in lines:
            try:
                self.consume_line(raw_line.decode("utf-8", errors="replace"))
            except OSError:
                continue

    def poll(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        scanned = False
        if now >= self.next_scan_at:
            scanned = True
            self.next_scan_at = now + CODEX_REALTIME_LOG_SCAN_SECONDS
            latest = self.find_latest_log()
            if latest:
                self.select_log(latest)
        self.read_appended_lines()
        if self.active and not self.confirmed and now >= self.provisional_until:
            self.set_active(False)
        if (
            self.active
            and self.confirmed
            and scanned
            and self.process_id is not None
            and not self._process_is_running(self.process_id)
        ):
            self.set_active(False)
        return self.active


def render_realtime_orb(elapsed_seconds: float) -> Image.Image:
    """Render Codex's blue/cyan/ivory realtime-voice visual for the Muse."""
    canvas = Image.new("RGBA", (MUSE_DISPLAY_WIDTH, MUSE_DISPLAY_HEIGHT), (13, 17, 23, 255))
    work_size = 128
    half = (work_size - 1) / 2.0
    phase = elapsed_seconds
    breath = 0.5 + 0.5 * math.sin(phase * 4.0)
    pixels: list[tuple[int, int, int, int]] = []
    for py in range(work_size):
        ny = (py - half) / half
        for px in range(work_size):
            nx = (px - half) / half
            radius = math.hypot(nx, ny)
            angle = math.atan2(ny, nx)
            boundary = (
                0.79
                + 0.060 * math.sin(3.0 * angle + phase * 2.8)
                + 0.038 * math.sin(5.0 * angle - phase * 2.0)
                + 0.026 * math.sin(2.0 * angle + phase * 4.2)
            )
            edge = (boundary - radius) / 0.055
            if edge <= -1.0:
                pixels.append((0, 0, 0, 0))
                continue
            alpha = max(0.0, min(1.0, 0.5 + edge * 0.5))
            alpha = alpha * alpha * (3.0 - 2.0 * alpha)

            cyan_x = nx + 0.32 * math.sin(phase * 1.9)
            cyan_y = ny - 0.26 * math.cos(phase * 1.5)
            cyan = math.exp(-2.2 * (cyan_x * cyan_x + cyan_y * cyan_y))
            ivory_x = nx - 0.42 * math.cos(phase * 2.3)
            ivory_y = ny + 0.38 * math.sin(phase * 1.8)
            ivory = math.exp(-5.0 * (ivory_x * ivory_x + ivory_y * ivory_y))
            shimmer = 0.5 + 0.5 * math.sin(phase * 4.6 + nx * 2.3 - ny * 1.7)
            cyan = min(0.82, 0.25 + 0.52 * cyan + 0.10 * shimmer)
            ivory = min(0.72, 0.58 * ivory + 0.08 * shimmer)

            blue = (1.0, 129.0, 254.0)
            pale = (164.0, 239.0, 255.0)
            warm = (255.0, 253.0, 239.0)
            red = blue[0] * (1.0 - cyan) + pale[0] * cyan
            green = blue[1] * (1.0 - cyan) + pale[1] * cyan
            blue_channel = blue[2] * (1.0 - cyan) + pale[2] * cyan
            red = red * (1.0 - ivory) + warm[0] * ivory
            green = green * (1.0 - ivory) + warm[1] * ivory
            blue_channel = blue_channel * (1.0 - ivory) + warm[2] * ivory
            pixels.append((int(red), int(green), int(blue_channel), int(255 * alpha)))

    orb = Image.new("RGBA", (work_size, work_size))
    orb.putdata(pixels)
    # The physical 320x240 TFT makes the original slow WebGL-style drift look
    # static. A visible 8% breathing cycle keeps the same visual language while
    # making motion unambiguous even when the USB display drops an occasional
    # frame.
    orb_size = int(round(148.0 * (0.92 + 0.16 * breath)))
    orb = orb.resize((orb_size, orb_size), Image.Resampling.LANCZOS)
    alpha = orb.getchannel("A")
    glow_strength = 0.24 + 0.24 * breath
    glow_alpha = alpha.filter(ImageFilter.GaussianBlur(11)).point(
        lambda value: value * glow_strength
    )
    glow = Image.new("RGBA", (orb_size, orb_size), (55, 156, 255, 0))
    glow.putalpha(glow_alpha)
    bob = int(round(7.0 * math.sin(phase * 2.6)))
    position = ((MUSE_DISPLAY_WIDTH - orb_size) // 2, (MUSE_DISPLAY_HEIGHT - orb_size) // 2 + bob)
    canvas.alpha_composite(glow, position)
    canvas.alpha_composite(orb, position)
    return canvas


class NativeMuseRuntime:
    """Host controls and a black Muse backdrop while Codex renders the pet."""

    def __init__(
        self,
        monitor: Monitor | None,
        requested_monitor: int | None,
        hotkeys: WindowsCodexHotkeys,
        status: BridgeStatus,
        overlay_controller: CodexNativeOverlayController | None = None,
        root: Any | None = None,
        background_window_api: Win32BackgroundWindowApi | None = None,
        realtime_state: CodexRealtimeState | None = None,
        media_controller: WindowsMediaPauseController | None = None,
    ):
        self.monitor = monitor
        self.requested_monitor = requested_monitor
        self.preferred_monitor_name = monitor.name if monitor else None
        self.display_connected = monitor is not None
        self.monitor_error_reported = False
        self.monitors: list[Monitor] = []
        self.hotkey_controller = HotkeyRetryController(hotkeys)
        self.status = status
        self.realtime_state = realtime_state
        self.realtime_active = False
        self.media_controller = media_controller
        self.overlay_controller = overlay_controller or CodexNativeOverlayController()
        self.background_window_api = background_window_api or Win32BackgroundWindowApi()
        self.native_window: NativeWindowInfo | None = None
        self.waiting_reason: str | None = (
            "relocating" if monitor is not None else "muse_missing"
        )
        self.runtime_error: str | None = None
        self.last_status_write_at = 0.0
        self.root = root or tk.Tk()
        self.root.withdraw()
        self.root.title("ChatPET Background")
        self.root.configure(background=MUSE_NATIVE_BACKGROUND)
        self.root.resizable(False, False)
        self.root.minsize(MUSE_DISPLAY_WIDTH, MUSE_DISPLAY_HEIGHT)
        self.root.maxsize(MUSE_DISPLAY_WIDTH, MUSE_DISPLAY_HEIGHT)
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", False)
        self.root.configure(cursor="none")
        self.root.bind("<Escape>", lambda _event: self.close())
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.background_window_api.stabilize(self.root)
        set_dictation_callback = getattr(hotkeys, "set_dictation_state_callback", None)
        if callable(set_dictation_callback):
            set_dictation_callback(self.handle_dictation_state)
        set_action_sent_callback = getattr(hotkeys, "set_action_sent_callback", None)
        if callable(set_action_sent_callback):
            set_action_sent_callback(self.handle_action_sent)
        if monitor is not None:
            self.attach_monitor(monitor, announce=False)

    @staticmethod
    def monitor_geometry(monitor: Monitor) -> str:
        return (
            f"{MUSE_DISPLAY_WIDTH}x{MUSE_DISPLAY_HEIGHT}"
            f"{monitor.left:+d}{monitor.top:+d}"
        )

    def window_is_mapped(self) -> bool:
        try:
            return self.display_connected and bool(self.root.winfo_ismapped())
        except tk.TclError:
            return False

    def background_is_ready(self) -> bool:
        monitor = self.monitor
        if monitor is None or not self.window_is_mapped():
            return False
        try:
            return (
                self.root.winfo_width() == MUSE_DISPLAY_WIDTH
                and self.root.winfo_height() == MUSE_DISPLAY_HEIGHT
                and self.root.winfo_x() == monitor.left
                and self.root.winfo_y() == monitor.top
            )
        except tk.TclError:
            return False

    def native_overlay_payload(self) -> dict[str, Any] | None:
        if self.native_window is None:
            return None
        on_muse = bool(
            self.monitor
            and rect_is_contained_by_monitor(self.native_window.rect, self.monitor)
        )
        payload = self.native_window.payload(on_muse)
        diagnostic_payload = getattr(
            self.overlay_controller,
            "diagnostic_payload",
            None,
        )
        if callable(diagnostic_payload):
            payload.update(diagnostic_payload())
        return payload

    def output_is_ready(self) -> bool:
        payload = self.native_overlay_payload()
        return bool(
            self.runtime_error is None
            and self.waiting_reason is None
            and self.background_is_ready()
            and payload
            and payload["visible"]
            and not payload["iconic"]
            and payload["on_muse"]
        )

    def publish_status(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self.last_status_write_at < STATUS_MIN_WRITE_SECONDS:
            return
        mapped = self.window_is_mapped()
        ready = self.output_is_ready()
        state = "error" if self.runtime_error else "ready" if ready else "waiting"
        waiting_reason = self.waiting_reason
        if state == "waiting" and waiting_reason is None:
            waiting_reason = "relocating" if self.display_connected else "muse_missing"
        self.status.publish(
            state,
            self.monitor,
            mapped,
            0,
            None,
            self.runtime_error,
            waiting_reason=waiting_reason if state == "waiting" else None,
            native_overlay=self.native_overlay_payload(),
            output_ready=ready,
        )
        self.last_status_write_at = now

    def heartbeat(self) -> None:
        self.publish_status(force=True)
        self.root.after(STATUS_HEARTBEAT_MS, self.heartbeat)

    def place_background_behind_pet(self) -> None:
        window = self.native_window
        if window is not None and window.visible and not window.iconic:
            placed = self.background_window_api.place_behind(self.root, window)
        else:
            placed = self.background_window_api.raise_without_activation(self.root)
        if not placed:
            self.root.lift()

    def enforce_monitor_geometry(self, expected_name: str) -> None:
        monitor = self.monitor
        if (
            not self.display_connected
            or monitor is None
            or monitor.name != expected_name
        ):
            return
        self.root.geometry(self.monitor_geometry(monitor))
        self.root.attributes("-topmost", False)
        # Stay in the normal z-order band and explicitly suppress activation.
        # The native pet remains above this opaque black background.
        self.place_background_behind_pet()

    def attach_monitor(self, monitor: Monitor, announce: bool) -> None:
        was_connected = self.display_connected
        self.monitor = monitor
        self.display_connected = True
        self.preferred_monitor_name = monitor.name
        self.waiting_reason = "relocating"
        geometry = self.monitor_geometry(monitor)
        self.root.geometry(geometry)
        # Tk's deiconify explicitly activates its window even when
        # WS_EX_NOACTIVATE is set. Map the real HWND with SW_SHOWNOACTIVATE.
        if not self.background_window_api.show_without_activation(
            self.root,
            monitor.left,
            monitor.top,
            MUSE_DISPLAY_WIDTH,
            MUSE_DISPLAY_HEIGHT,
        ):
            self.root.deiconify()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", False)
        self.root.geometry(geometry)
        self.place_background_behind_pet()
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
        self.publish_status(force=True)

    def detach_monitor(self) -> None:
        if self.display_connected:
            print(
                "Muse display disconnected; releasing the native Codex pet",
                flush=True,
            )
        self.display_connected = False
        self.monitor = None
        self.native_window = None
        self.waiting_reason = "muse_missing"
        self.runtime_error = None
        self.root.withdraw()
        self.publish_status(force=True)

    def poll_native_overlay(self, monitors: list[Monitor] | None = None) -> None:
        if not self.display_connected or self.monitor is None:
            self.waiting_reason = "muse_missing"
            self.publish_status()
            return
        monitors = monitors if monitors is not None else self.monitors
        try:
            window, reason = self.overlay_controller.poll(self.monitor, monitors)
            self.native_window = window
            self.waiting_reason = reason
            self.place_background_behind_pet()
            self.runtime_error = None
        except OSError as error:
            self.runtime_error = f"Native Codex pet positioning failed: {error}"
            self.waiting_reason = "relocating"
            print(self.runtime_error, flush=True)
        self.publish_status(force=self.waiting_reason is None or self.runtime_error is not None)

    def poll_monitor(self) -> None:
        try:
            monitors = enumerate_monitors()
            self.monitors = monitors
            self.monitor_error_reported = False
        except OSError as error:
            if not self.monitor_error_reported:
                print(f"Monitor enumeration failed: {error}", flush=True)
                self.monitor_error_reported = True
            self.runtime_error = f"Monitor enumeration failed: {error}"
            self.publish_status(force=True)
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
            self.poll_native_overlay(monitors)
        self.root.after(MONITOR_POLL_MS, self.poll_monitor)

    def handle_dictation_state(self, active: bool) -> None:
        if self.media_controller:
            self.media_controller.set_reason(MEDIA_REASON_DICTATION, active)

    def sync_realtime_media(self, active: bool) -> None:
        if active == self.realtime_active:
            return
        self.realtime_active = active
        if self.media_controller:
            self.media_controller.set_reason(MEDIA_REASON_LIVE, active)
        print(f"Realtime voice: {'active' if active else 'inactive'}", flush=True)

    def handle_action_sent(self, action: CodexAction) -> None:
        if self.realtime_state:
            self.realtime_state.note_action(action)
            self.sync_realtime_media(self.realtime_state.poll())

    def poll_realtime(self) -> None:
        if self.realtime_state:
            self.sync_realtime_media(self.realtime_state.poll())
        self.root.after(CODEX_REALTIME_POLL_MS, self.poll_realtime)

    def handle_action(self, _action: CodexAction) -> None:
        if not self.display_connected:
            return
        # Codex may recreate or wake its overlay as a result of the shortcut.
        self.root.after(50, lambda: self.poll_native_overlay(self.monitors))
        self.root.after(250, lambda: self.poll_native_overlay(self.monitors))

    def poll_hotkeys(self) -> None:
        self.hotkey_controller.poll(self.root, self.handle_action)
        self.root.after(20, self.poll_hotkeys)

    def close(self) -> None:
        self.display_connected = False
        self.monitor = None
        self.native_window = None
        self.waiting_reason = "muse_missing"
        self.root.withdraw()
        self.publish_status(force=True)
        self.hotkey_controller.close()
        if self.media_controller:
            self.media_controller.close()
        self.root.destroy()

    def run(self) -> None:
        self.heartbeat()
        self.root.after(0, self.poll_monitor)
        self.root.after(0, self.poll_hotkeys)
        self.root.after(0, self.poll_realtime)
        self.root.mainloop()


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
        realtime_state: CodexRealtimeState | None,
        hotkeys: WindowsCodexHotkeys,
        overlay_mirror: CodexOverlayMirror | None,
        pet_selection: CodexPetSelection | None,
        status: BridgeStatus,
        media_controller: WindowsMediaPauseController | None = None,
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
        self.realtime_state = realtime_state
        self.realtime_active = False
        self.realtime_started_at = time.monotonic()
        self.hotkeys = hotkeys
        self.hotkey_controller = HotkeyRetryController(hotkeys)
        self.overlay_mirror = overlay_mirror
        self.pet_selection = pet_selection
        self.status = status
        self.media_controller = media_controller
        self.manual_until = 0.0
        self.frame_index = 0
        self.animation_timer: str | None = None
        self.frame_count = 0
        self.last_frame_at: float | None = None
        self.last_status_write_at = 0.0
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
        set_dictation_callback = getattr(hotkeys, "set_dictation_state_callback", None)
        if callable(set_dictation_callback):
            set_dictation_callback(self.handle_dictation_state)
        set_action_sent_callback = getattr(hotkeys, "set_action_sent_callback", None)
        if callable(set_action_sent_callback):
            set_action_sent_callback(self.handle_action_sent)
        if monitor is not None:
            self.attach_monitor(monitor, announce=False)

    def window_is_mapped(self) -> bool:
        try:
            return self.display_connected and bool(self.root.winfo_ismapped())
        except tk.TclError:
            return False

    def publish_status(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self.last_status_write_at < STATUS_MIN_WRITE_SECONDS:
            return
        mapped = self.window_is_mapped()
        state = "ready" if mapped and self.frame_count > 0 else "waiting"
        self.status.publish(
            state,
            self.monitor,
            mapped,
            self.frame_count,
            self.last_frame_at,
        )
        self.last_status_write_at = now

    def record_frame(self) -> None:
        self.frame_count += 1
        self.last_frame_at = time.time()
        self.publish_status(force=self.frame_count == 1)

    def heartbeat(self) -> None:
        self.publish_status(force=True)
        self.root.after(STATUS_HEARTBEAT_MS, self.heartbeat)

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
        self.publish_status(force=True)

    def detach_monitor(self) -> None:
        if self.display_connected:
            print("Muse display disconnected; waiting for reconnect", flush=True)
        self.display_connected = False
        self.monitor = None
        self.root.withdraw()
        self.publish_status(force=True)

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
        changed = state in ANIMATIONS and state != self.state
        if changed:
            print(f"Pet state: {state}")
            self.state = state
        if changed or (manual and state in ANIMATIONS):
            self.frame_index = 0
            self.schedule_animation(0)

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

    def set_realtime_active(self, active: bool) -> None:
        if active == self.realtime_active:
            return
        self.realtime_active = active
        if self.media_controller:
            self.media_controller.set_reason(MEDIA_REASON_LIVE, active)
        self.realtime_started_at = time.monotonic()
        self.frame_index = 0
        print(f"Realtime voice: {'active' if active else 'inactive'}", flush=True)
        self.schedule_animation(0)

    def poll_realtime(self) -> None:
        if self.realtime_state:
            self.set_realtime_active(self.realtime_state.poll())
        self.root.after(CODEX_REALTIME_POLL_MS, self.poll_realtime)

    def handle_action(self, action: CodexAction) -> None:
        if not self.overlay_mirror or not self.overlay_mirror.available:
            self.set_state(action.pet_state, manual=True)
        monitor = self.monitor
        if self.display_connected and monitor is not None:
            self.root.after(
                MONITOR_REPOSITION_DELAY_MS,
                lambda name=monitor.name: self.enforce_monitor_geometry(name),
            )

    def handle_dictation_state(self, active: bool) -> None:
        if self.media_controller:
            self.media_controller.set_reason(MEDIA_REASON_DICTATION, active)

    def handle_action_sent(self, action: CodexAction) -> None:
        if self.realtime_state:
            self.realtime_state.note_action(action)
            self.set_realtime_active(self.realtime_state.poll())

    def poll_hotkeys(self) -> None:
        self.hotkey_controller.poll(self.root, self.handle_action)
        self.root.after(20, self.poll_hotkeys)

    def close(self) -> None:
        self.display_connected = False
        self.monitor = None
        self.publish_status(force=True)
        self.hotkey_controller.close()
        if self.media_controller:
            self.media_controller.close()
        self.root.destroy()

    def schedule_animation(self, delay_ms: int) -> None:
        if self.animation_timer is not None:
            try:
                self.root.after_cancel(self.animation_timer)
            except tk.TclError:
                pass
        self.animation_timer = self.root.after(delay_ms, self.animate)

    def animate(self) -> None:
        self.animation_timer = None
        if self.realtime_active:
            frame = render_realtime_orb(time.monotonic() - self.realtime_started_at)
            self.photo = ImageTk.PhotoImage(frame)
            self.label.configure(image=self.photo)
            self.record_frame()
            self.schedule_animation(CODEX_REALTIME_ORB_FRAME_MS)
            return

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
                self.record_frame()
                self.schedule_animation(CODEX_OVERLAY_POLL_MS)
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
        self.record_frame()
        self.frame_index = (self.frame_index + 1) % len(frames)
        self.schedule_animation(duration)

    def run(self) -> None:
        self.animate()
        self.poll_state()
        self.poll_realtime()
        if not self.preview:
            self.poll_monitor()
        self.heartbeat()
        self.root.after(0, self.poll_hotkeys)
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
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--display-mode",
        choices=DISPLAY_MODES,
        help=(
            "native moves the real Codex pet (default); independent renders local "
            "sprites; screen-mirror captures the visible Codex overlay"
        ),
    )
    mode_group.add_argument(
        "--overlay-mirror",
        dest="display_mode",
        action="store_const",
        const="screen-mirror",
        help="Legacy alias for --display-mode screen-mirror",
    )
    mode_group.add_argument(
        "--no-overlay-mirror",
        dest="display_mode",
        action="store_const",
        const="independent",
        help="Legacy alias for --display-mode independent",
    )
    parser.add_argument("--sessions-root", type=Path, help="Override the Codex sessions directory")
    parser.add_argument(
        "--realtime-logs-root",
        type=Path,
        help="Override the Codex Desktop log directory used to detect Live voice",
    )
    parser.add_argument(
        "--status-file",
        type=Path,
        help="Override the atomic bridge heartbeat file",
    )
    parser.add_argument(
        "--dry-run-actions",
        action="store_true",
        help="Log Muse hotkeys without activating Codex or sending its shortcut",
    )
    parser.add_argument(
        "--no-pause-media",
        action="store_true",
        help="Do not pause Windows media during Muse dictation or Live voice",
    )
    parser.set_defaults(display_mode="native")
    args = parser.parse_args(argv)
    if args.preview and args.display_mode == "native":
        parser.error(
            "--preview requires --display-mode independent or screen-mirror; "
            "native mode moves the real Codex pet"
        )
    # Preserve the old parsed attribute for callers that inspect the namespace.
    args.overlay_mirror = args.display_mode == "screen-mirror"
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.list_monitors:
        monitors = enumerate_monitors()
        for monitor in monitors:
            role = "primary" if monitor.primary else "secondary"
            print(
                f"Monitor {monitor.index}: {monitor.name} {monitor.width}x{monitor.height} "
                f"at {monitor.left},{monitor.top} ({role})"
            )
        return 0

    instance_mutex = BridgeInstanceMutex(Path(__file__))
    instance_mutex.acquire()
    status = BridgeStatus(args.status_file, args.display_mode)
    hotkeys: WindowsCodexHotkeys | None = None
    media_controller: WindowsMediaPauseController | None = None
    try:
        status.publish("waiting", None, False, 0, waiting_reason="muse_missing")
        monitors = enumerate_monitors()
        for monitor in monitors:
            role = "primary" if monitor.primary else "secondary"
            print(
                f"Monitor {monitor.index}: {monitor.name} {monitor.width}x{monitor.height} "
                f"at {monitor.left},{monitor.top} ({role})"
            )

        monitor = choose_monitor(monitors, args.monitor, args.preview)
        initial_reason = "muse_missing" if monitor is None else (
            "relocating" if args.display_mode == "native" else None
        )
        status.publish(
            "waiting",
            monitor,
            False,
            0,
            waiting_reason=initial_reason,
        )
        if monitor is None:
            requested = f" {args.monitor}" if args.monitor is not None else ""
            print(
                f"Muse monitor{requested} is not connected; waiting for a 320x240 display",
                flush=True,
            )
        else:
            print(
                f"Using monitor {monitor.index}: {monitor.name} "
                f"at {monitor.left},{monitor.top}"
            )

        hotkeys = WindowsCodexHotkeys(dry_run=args.dry_run_actions)
        if os.name == "nt" and not args.no_pause_media and not args.dry_run_actions:
            media_controller = WindowsMediaPauseController()
        if args.display_mode == "native":
            print(
                "Native strict mode: moving the real Codex pet window; "
                "use Wake Pet if it is tucked away",
                flush=True,
            )
            realtime_state = (
                CodexRealtimeState(args.realtime_logs_root)
                if media_controller is not None
                else None
            )
            if realtime_state:
                roots = ", ".join(str(root) for root in realtime_state.roots)
                print(f"Following Codex realtime voice for media pause in {roots}")
            NativeMuseRuntime(
                monitor,
                args.monitor,
                hotkeys,
                status,
                realtime_state=realtime_state,
                media_controller=media_controller,
            ).run()
            return 0

        archive = locate_codex_asar(args.app_asar)
        sheets = load_codex_sprites(archive)
        config_path = Path.home() / ".codex" / "config.toml"
        selected_avatar_id, _pet_width = read_codex_desktop_settings(config_path)
        sheet = sheets.get(selected_avatar_id or "codex", sheets["codex"])
        sessions_root = args.sessions_root or Path.home() / ".codex" / "sessions"
        session_state = (
            None
            if args.no_auto_state or args.state_file
            else CodexSessionState(sessions_root)
        )
        if session_state:
            print(f"Following Codex activity in {sessions_root}")
        realtime_state = (
            None
            if (args.no_auto_state or args.state_file) and media_controller is None
            else CodexRealtimeState(args.realtime_logs_root)
        )
        if realtime_state:
            roots = ", ".join(str(root) for root in realtime_state.roots)
            print(f"Following Codex realtime voice in {roots}")
        overlay_mirror = (
            CodexOverlayMirror(sheets)
            if args.display_mode == "screen-mirror"
            else None
        )
        pet_selection = (
            CodexPetSelection(sheets, config_path, selected_avatar_id or "codex")
            if args.display_mode == "independent"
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
            realtime_state,
            hotkeys,
            overlay_mirror,
            pet_selection,
            status,
            media_controller,
        ).run()
    except Exception as error:
        status.publish_error(error)
        raise
    finally:
        if hotkeys is not None:
            hotkeys.close()
        if media_controller is not None:
            media_controller.close()
        instance_mutex.close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1)
