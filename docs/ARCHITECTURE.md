# Architecture and technical handoff

This document is the starting point for a developer or another coding agent
continuing ChatG-PET Muse.

## System overview

ChatG-PET has two cooperating parts:

1. ESP32-S3 firmware on the Muse Radio exposes one composite USB device.
2. A local Windows Python bridge mirrors Codex Desktop state to the Muse screen
   and translates private Muse HID signals into Codex shortcuts.

No Wi-Fi service participates in the ChatG-PET runtime.

## Composite USB profile

The application device uses Espressif VID `0x303A` and project PID `0x2986`.
Its active functions are:

- vendor display interface for the Espressif indirect display driver;
- UAC speaker output;
- UAC stereo microphone input;
- HID keyboard and consumer controls.

The display interface string is
`esp32s3udisp0_R320x240_Ejpg4_Fps10_Bl64`. The bootloader uses Espressif USB ID
`303A:1001` and is the only mode that exposes a flashable COM port.

USB descriptors and UAC behavior live under
`components/espressif__usb_device_uac/`. Do not replace this component with an
unmodified upstream copy: it contains the display, stereo microphone, HID, and
audio timing changes required by this project.

## Firmware entry path

`platformio.ini` defines the only supported release environment:
`chatg_pet_muse`. Its important flags are:

- `ENABLE_CODEX_MUSE=1`;
- `ENABLE_USB_DISPLAY=1`;
- `ENABLE_USB_AUDIO=1`;
- `ENABLE_USB_MIC=1`;
- `MUSE_USB_AUDIO_SAMPLE_RATE=48000`;
- Spotify, AirPlay, Wi-Fi runtime services, and USB debug CDC disabled.

`RadioV01/RadioV01.ino` returns directly from `setup()` and `loop()` through the
`codexMuseSetup()` and `codexMuseLoop()` path when `ENABLE_CODEX_MUSE` is set.
The historical radio implementation remains in the source tree but is not
entered at runtime.

## Audio and microphones

The Muse Radio ES8388 codec uses two differential microphone inputs. The
firmware configures the real stereo capture path and exposes two USB input
channels. Do not replace it with a duplicated mono stream. The working profile
uses the validated high-gain codec setup and no software noise gate.

Microphone samples are transferred from the codec to UAC in 10 ms batches on
the audio core. Batching keeps the per-millisecond TinyUSB service path and the
USB display renderer responsive while Windows holds the microphone endpoint
open, including after a PTT cycle.

The same USB device exposes stereo speaker playback. USB audio servicing and
display transfers share the native USB stack, so changes must be tested with
simultaneous display updates, playback, and capture.

## Windows bridge

`tools/codex_muse_bridge/codex_muse.py`:

- discovers the secondary 320 x 240 monitor;
- polls the Windows display topology, hides the rendering window while the Muse
  is disconnected, and restores an exact 320 x 240 borderless window after a
  hot-plug event;
- loads every built-in pet from the locally installed Codex application;
- follows `desktop.selected-avatar-id` in `~/.codex/config.toml` while rendering
  independently from the optional Codex floating pet window;
- derives animation state and visible activity text from local Codex task data;
- optionally mirrors the visible floating pet and bubble with
  `--overlay-mirror`;
- listens for F13-F20 without letting those private keys act in other apps;
- focuses Codex and emits the mapped shortcut;
- holds and releases `Ctrl+Shift+D` for physical PTT.

The bridge never distributes OpenAI pet assets. It reads them from the locally
installed Codex Desktop application at runtime.

## PTT state flow

```text
Volume press -> firmware debounces GPIO48 -> HID F13 key-down
             -> bridge focuses Codex -> Ctrl+Shift+D key-down

Volume release -> firmware debounces GPIO48 -> HID F13 key-up
               -> bridge releases Ctrl+Shift+D -> Codex submits dictation
```

Firmware retries a HID state transition until USB accepts it. The bridge has
timeouts for lost release reports. Preserve both press and release edges in any
future controller implementation.

## Release artifacts

`BUILD_FIRMWARE.cmd` runs `scripts/build_release.ps1`, which builds PlatformIO,
copies `firmware.factory.bin`, and writes its SHA-256 file. A release is ready
only when all of these pass:

1. PlatformIO environment `chatg_pet_muse` builds successfully.
2. esptool `image-info` recognizes an ESP32-S3 image with valid checksum/hash.
3. `tools/codex_muse_bridge/test_codex_muse.py` passes.
4. `DIAGNOSTIC.cmd` passes with a connected Muse Radio.
5. Display animation, speaker playback, stereo microphone, PTT press/release,
   and all mapped controls are checked on Windows.

## Known engineering debt

- The hybrid build compiles many historical radio/network dependencies and is
  slow from a clean checkout.
- Built-in pets are detected with palette-independent chroma matching. Custom
  user-created pets fall back to live foreground extraction and may need a
  dedicated matcher if their artwork is entirely monochrome.
- The Windows bridge is a background process without a tray UI or automatic
  login startup.
- Display-driver installation still requires Windows administrator approval.
- Entering the ESP32-S3 bootloader requires a physical BOOT/RESET action.

Keep a minimal-build refactor separate from functional USB/audio changes. The
current large build is slow, but it is the proven baseline.
