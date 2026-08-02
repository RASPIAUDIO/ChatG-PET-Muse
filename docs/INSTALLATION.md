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
   installs Pillow there.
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

The bridge automatically finds the small secondary display. It reads the
selected pet asset from the locally installed Codex Desktop application and
infers animation and visible activity text from local Codex task data. OpenAI
assets are not copied into this repository.

To show the pet only on the Muse, open **Codex Settings > Personalization >
Pets** and click **Tuck Away Pet**. The Muse remains an extended 320 x 240
Windows display; only the floating pet on the primary screen is hidden.

## Daily startup

After a Windows restart:

1. connect the Muse Radio;
2. open Codex Desktop;
3. double-click **Start ChatG-PET Muse** on the Desktop.

The bridge runs in the background and writes logs to:

- `tools/codex_muse_bridge/bridge.log`;
- `tools/codex_muse_bridge/bridge-error.log`.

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
