# Install on a new Windows machine

This procedure is for a new Muse Radio and a Windows machine with no embedded
development tools installed.

## Requirements

- 64-bit Windows 10 or Windows 11;
- Codex Desktop installed and signed in;
- the Muse Radio application USB port and a data-capable USB cable;
- Internet access for the first installation;
- administrator access for the USB display driver.

You do not need Git, Visual Studio Code, PlatformIO, or an Arduino IDE to use
the prebuilt firmware.

## Installation steps

1. On the GitHub project page, select **Code > Download ZIP**.
2. Extract the complete archive to a normal folder. Do not run scripts from the
   ZIP preview.
3. Connect the Muse Radio application USB port.
4. Double-click `INSTALL_WINDOWS.cmd`.
5. The installer finds Python 3. If it is missing, it installs Python for the
   current user with `winget`.
6. It creates a private environment in `tools/codex_muse_bridge/.venv` and
   installs Pillow and the Windows media-session support there.
7. If ChatG-PET firmware is not detected, follow the displayed BOOT/RESET
   instructions. The factory image is checked with SHA-256 before flashing.
8. Accept the Windows administrator prompt for the USB display driver.
9. The installer selects **Extend these displays**, creates a Desktop shortcut,
   and starts the bridge in the background.

## Enter the ESP32-S3 bootloader

The normal ChatG-PET USB profile intentionally has no serial console. A COM
port appears only in the ROM bootloader:

1. keep the application USB cable connected;
2. hold **BOOT**;
3. tap and release **RESET** while BOOT remains held;
4. release **BOOT** after the Windows connection sound;
5. press Enter in the installer.

The flasher detects Espressif bootloader devices with USB ID `303A:1001`. If
several Espressif boards are connected, run:

```powershell
FLASH_FIRMWARE.cmd -Port COM19
```

Replace `COM19` with the bootloader port shown by Windows Device Manager.

## USB display driver

The installer downloads the signed driver distributed by Espressif:
[xfz1986 USB Graphic](https://dl.espressif.com/AE/esp-iot-solution/xfz1986_usb_graphic_250224_rc_sign.exe).
It requires a valid Authenticode signature and an expected signer before it
requests administrator elevation. The currently distributed executable is
signed by `Airspace Intelligent Technology (Changzhou) Co., Ltd.`.

Some Windows 11 systems may already have a compatible driver. In that case the
installer keeps it. Windows 10 commonly requires the explicit installation.

## Select audio devices

Open **Settings > System > Sound**:

1. Under **Output**, select `Speakers (... - Muse Radio)`.
2. Under **Input**, select `Microphone (... - Muse Radio)`.
3. Speak toward the radio and confirm the input meter moves.
4. In Codex Desktop, select the same microphone if the app does not follow the
   Windows default input.

A USB descriptor update can create a newly numbered Windows endpoint. Reselect
the newest Muse Radio entry in Codex or Audacity if an application retained an
older one.

## Configure the display

Open **Settings > System > Display**:

- select **Extend these displays**;
- keep the Muse display at 320 x 240 in landscape orientation;
- place its rectangle next to the primary display.

The bridge automatically finds the small secondary display. It locates the
native floating pet window and moves that one real Codex surface onto the Muse.
It does not make a screen copy, load a pet asset, or run a second animation.
The black bridge window sits behind the Codex window, so no duplicate pet
remains visible on the primary display. No firmware update is required for this
native display mode; Windows sends the composed window through the existing
Muse display driver.

Leave the Codex pet awake. **Tuck Away Pet** hides the only native pet and the
Muse will correctly remain black with `waiting_reason: "pet_hidden"`. Choose
**Wake Pet** in Codex (or enter `/pet`) to reveal it; the bridge transfers the
window on its next 500 ms poll. Pet animation, the activity bubble, pet changes,
and the Live Orb then come directly from Codex and therefore stay synchronized.

For a larger, balanced character on the Muse, set Codex's pet size to **136 px**.
The corresponding configuration entry is:

```toml
[desktop]
avatar-overlay-mascot-width-px = 136
```

Restart Codex after changing `config.toml` outside the application. The bridge
also supports other values in Codex's 80-224 px range. It centres the native
surface horizontally and, on a 240 px Muse, raises it by a net 26 px to leave
more room for native activity UI. The top anchor is clamped to prevent clipping
with larger pets. The bridge does not resize the surface or overwrite Codex's
persisted global state.

If the pet is visible but static, check the Windows animation-effects setting
under Accessibility (called reduced motion on some versions). Codex respects
that operating-system preference. `DIAGNOSTIC.cmd` reports a warning when
animations are disabled.

The default launch uses `--display-mode native`. Historical renderers are
available only for explicit diagnosis or rollback:

```powershell
tools\codex_muse_bridge\start_codex_muse.cmd --display-mode independent
tools\codex_muse_bridge\start_codex_muse.cmd --display-mode screen-mirror
```

`screen-mirror` requires the floating pet to remain visible on the PC and is a
best-effort reconstruction, not a pixel-exact mirror. The compatibility aliases
`--no-overlay-mirror` and `--overlay-mirror` select `independent` and
`screen-mirror` respectively. Preview mode is legacy-only and must name one of
those two modes explicitly.

## Daily startup

The installer creates a per-user scheduled task named **ChatG-PET Muse Bridge**.
It starts the bridge at logon with the interactive user token, waits if the Muse
is disconnected, and automatically attaches when the 320 x 240 display appears.
No manual launch is required after a Windows restart.

While the Muse is disconnected, the bridge removes its black background and
stops constraining the Codex window so it can return to the PC. Reconnecting the
Muse recreates the background and transfers the visible native pet again. The
same polling recovers automatically if Codex restarts or recreates its HWND.

The **Start ChatG-PET Muse** Desktop shortcut remains available to repair the
task registration or restart a bridge whose heartbeat is stale. A bridge
started from SSH or as a Windows service cannot render on the signed-in desktop;
the shortcut and scheduled task deliberately route startup to that interactive
session.

The bridge runs in the background and writes status and logs to:

- `tools/codex_muse_bridge/bridge-status.json`;
- `tools/codex_muse_bridge/bridge.log`;
- `tools/codex_muse_bridge/bridge-error.log`.

In native mode, a healthy `bridge-status.json` has `display_mode: "native"`,
`state: "ready"`, `output_ready: true`, a mapped background, and a visible
`native_overlay` with `on_muse: true`. `frame_count` stays `0` by design because
the bridge does not produce the image. A waiting status gives one of four
actionable reasons:

- `muse_missing`: connect the Muse and use **Extend these displays**;
- `pet_hidden`: choose **Wake Pet**;
- `codex_not_running`: start Codex Desktop and wake its pet;
- `relocating`: the native HWND is being reacquired or repositioned. If
  `native_overlay.reflow_timeout` becomes true, update Codex Desktop or verify
  that its native pet layout is enabled; the bridge deliberately never forces
  a resize. `native_overlay.centering_timeout` separately reports that Codex
  did not persist the requested optical-centre anchor.

Use `FLASH_FIRMWARE.cmd` to update only the firmware and `DIAGNOSTIC.cmd` to
check the complete installation.

## Installer options

```powershell
INSTALL_WINDOWS.cmd -SkipFlash
INSTALL_WINDOWS.cmd -SkipDriver
INSTALL_WINDOWS.cmd -SkipFlash -SkipDriver -NoShortcut
```

These options preserve the firmware, preserve the display driver, or install
only the bridge without creating a Desktop shortcut.
