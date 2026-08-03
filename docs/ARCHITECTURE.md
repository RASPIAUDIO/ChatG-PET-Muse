# Architecture and technical handoff

This document is the starting point for a developer or another coding agent
continuing ChatG-PET Muse.

## System overview

ChatG-PET has two cooperating parts:

1. ESP32-S3 firmware on the Muse Radio exposes one composite USB device.
2. A local Windows Python bridge moves Codex Desktop's native floating pet
   window to the Muse screen and translates private Muse HID signals into Codex
   shortcuts.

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

Speaker gain stays in signed UAC Q8.8 dB from Windows to the ES8388 instead of
being converted through percent and coarse analog steps. The advertised range
is -80 to 0 dB in 0.5 dB increments; the codec keeps its analog output at 0 dB
and applies that attenuation in the DAC registers. Local levels 1 through 31
are distributed evenly across the dB range, while level 0 uses mute. Preserve
the UAC2 `0x8000` silence sentinel separately from the feature-unit mute bit.

## Windows bridge

`tools/codex_muse_bridge/codex_muse.py`:

- discovers the secondary 320 x 240 monitor;
- uses `native` as its default display mode and finds the strict floating Codex
  overlay by its `Codex` title, `Chrome_WidgetWin_1` class, `ChatGPT.exe`
  ownership, while rejecting taskbar/resizable main-window traits;
- moves that HWND to the Muse with Win32 `SetWindowPos` without changing its
  size or z-order, activating it, or taking keyboard focus;
- reads Codex's official native pet width, computes its 192:208 layout, and
  centres it horizontally while raising it by 15% of the display height minus
  a 10 px visual correction; one focus-free move is converted by Codex into its
  own persisted internal anchor;
- keeps a non-topmost, borderless, black Tk window explicitly behind the Codex
  HWND, including if a future Electron build removes the pet's topmost style;
- polls monitor topology and the Codex HWND every 500 ms, reacquiring it after
  a Codex restart or overlay recreation;
- withdraws the black background and stops repositioning the pet while the Muse
  is disconnected, then recreates the background and transfers the pet after a
  reconnect;
- listens for F13-F20 without letting those private keys act in other apps;
- focuses Codex and emits the mapped shortcut;
- holds and releases `Ctrl+Shift+D` for physical PTT;
- pauses an identifiable playing Deezer/Windows media session for PTT and Live,
  then resumes only the exact session successfully paused by the bridge.

Native mode has no pet renderer. It does not load OpenAI sprites, parse Codex
sessions, run a second animation clock, or generate a substitute voice orb.
The pet, activity bubble, selection changes, button feedback, and Live Orb are
all drawn by Codex in its single native surface. This removes the independent
state and timing that previously caused the PC and Muse characters to diverge.

If the user chooses **Tuck Away Pet**, the strict HWND becomes hidden or is
temporarily destroyed. As long as `ChatGPT.exe` still runs, the bridge leaves
the Muse black, reports `pet_hidden`, and never calls a show or activation API.
**Wake Pet** makes Codex reveal or recreate its own window; the next poll moves
it to the Muse. Similarly, a missing Muse, a stopped Codex process, and a window
currently being moved report `muse_missing`, `codex_not_running`, and
`relocating` respectively.

The historical implementations remain behind explicit modes for diagnosis or
rollback:

- `--display-mode independent` loads installed pet sprites and runs the local
  session, bubble, animation, and Live Orb renderers;
- `--display-mode screen-mirror` reconstructs the visible Codex floating
  overlay. It requires that overlay to remain visible and is not pixel-exact.

The old `--no-overlay-mirror` and `--overlay-mirror` arguments are compatibility
aliases for `independent` and `screen-mirror`. Preview and synthetic state
arguments are legacy-mode features; native mode never enters those code paths.

### Status and health contract

`bridge-status.json` uses the mode-specific fields `display_mode`,
`waiting_reason`, `output_ready`, `animations_enabled`, and `native_overlay`.
The latter contains at least visibility, PID/HWND, window coordinates, and
`on_muse`. Native mode becomes `ready` only when its black background is mapped
and the visible Codex window is contained by the Muse monitor. Its
`frame_count` deliberately remains `0`, because the bridge renders no frames.
The same object reports `pet_size_px`, `current_anchor`, `target_anchor`,
`layout_profile`, `vertical_raise_px`, and placement completion/timeout
diagnostics. No global-state file is written by the bridge: Codex observes the
native move and persists the anchor itself.
After Win32 accepts a move, `native_overlay.move_succeeded`,
`reflow_observed`, and `reflow_timeout` distinguish normal Codex adaptation
from a window that remains oversized. The latter produces a specific legacy
pet-layout compatibility diagnostic without resizing Codex or using private
IPC.

The launcher and doctor treat the four expected waiting reasons as actionable
states instead of using frame production as native-mode health. The doctor also
warns when Windows animation effects are disabled: Codex respects the operating
system's reduced-motion preference, so a deliberately still native pet is not
a bridge animation failure.

## PTT state flow

```text
Volume press -> firmware debounces GPIO48 -> HID F13 key-down
             -> bridge focuses Codex -> Ctrl+Shift+D key-down immediately
             -> bridge requests a safe media pause asynchronously

Volume release -> firmware debounces GPIO48 -> HID F13 key-up
               -> bridge releases Ctrl+Shift+D -> Codex submits dictation
               -> bridge resumes its paused session unless Live is still active
```

The media coordinator uses named reasons (`dictation`, `live`) rather than a
Play/Pause toggle. It stores the Windows GSMTC session object only when
`TryPauseAsync` succeeds, and calls `TryPlayAsync` only if that same session is
still `PAUSED` after the final reason ends. Multiple ambiguous browser sessions
are left untouched. Media-control errors are non-fatal to pet display, audio,
and Codex buttons.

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
5. The native pet, activity bubble, and Live Orb move on the Muse with no second
   pet on the PC; volume and button changes are visible immediately.
6. Tuck Away/Wake Pet, Muse disconnect/reconnect, Codex restart, bridge restart,
   and Windows-session restart recovery are checked.
7. Speaker playback, stereo microphone, PTT press/release, and all mapped
   controls are checked on Windows.

## Known engineering debt

- The hybrid build compiles many historical radio/network dependencies and is
  slow from a clean checkout.
- The legacy independent and screen-mirror modes still depend on pet extraction
  and foreground matching. Custom monochrome pets may need a dedicated matcher
  there; native mode is unaffected.
- The Windows bridge has no tray UI. Its per-user scheduled task runs only with
  an interactive logon token because Tk cannot render from SSH or a service
  session.
- Display-driver installation still requires Windows administrator approval.
- Entering the ESP32-S3 bootloader requires a physical BOOT/RESET action.

Keep a minimal-build refactor separate from functional USB/audio changes. The
current large build is slow, but it is the proven baseline.
