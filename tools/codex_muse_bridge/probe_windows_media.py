#!/usr/bin/env python3
"""Print a read-only JSON snapshot of Windows media sessions."""

from __future__ import annotations

import asyncio
import argparse
import json
import time

from windows_media import (
    MEDIA_REASON_DICTATION,
    WinRTMediaSessionBackend,
    WindowsMediaPauseController,
)


async def probe() -> dict[str, object]:
    backend = WinRTMediaSessionBackend()
    sessions = await backend.sessions()
    return {
        "available": True,
        "sessions": [
            {
                "source_id": backend.source_id(session),
                "playback_status": backend.playback_status(session),
                "can_pause": backend.can_pause(session),
                "can_play": backend.can_play(session),
            }
            for session in sessions
        ],
    }


def pause_cycle() -> dict[str, object]:
    result: dict[str, object] = {"before": asyncio.run(probe())}
    controller = WindowsMediaPauseController()
    try:
        result["pause_completed"] = controller.set_reason(
            MEDIA_REASON_DICTATION,
            True,
            wait=True,
            timeout=10.0,
        )
        result["controller_paused"] = controller.diagnostic_payload()
        result["after_pause"] = asyncio.run(probe())
        time.sleep(1.0)
        result["resume_completed"] = controller.set_reason(
            MEDIA_REASON_DICTATION,
            False,
            wait=True,
            timeout=10.0,
        )
        result["after_resume"] = asyncio.run(probe())
    finally:
        controller.close(timeout=10.0)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pause-cycle",
        action="store_true",
        help="Pause one safe active session for one second, then resume it",
    )
    args = parser.parse_args()
    try:
        payload = pause_cycle() if args.pause_cycle else asyncio.run(probe())
    except Exception as error:
        payload = {
            "available": False,
            "error": f"{type(error).__name__}: {error}",
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 1
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
