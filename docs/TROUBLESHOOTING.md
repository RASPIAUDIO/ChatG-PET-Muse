# Troubleshooting

Start with `DIAGNOSTIC.cmd`. It checks the main USB device, display driver,
audio endpoints, HID controls, bridge environment, bridge process, and Codex
Desktop.

## No secondary display

1. Confirm the radio appears as USB device `303A:2986`.
2. Run `INSTALL_WINDOWS.cmd -SkipFlash` to install missing Windows components.
3. In Display settings, select **Extend these displays**.
4. Unplug and reconnect the application USB cable.

The driver is distributed by Espressif and must have a valid Authenticode
signature. Do not enable Windows test-signing mode for this release.

## The pet does not move

- open Codex Desktop and its pet on the primary display;
- run `START_CHATG_PET.cmd`;
- inspect `tools/codex_muse_bridge/bridge-error.log`;
- keep only one bridge instance running.

Preview the bridge without a Muse display:

```powershell
tools\codex_muse_bridge\start_codex_muse.cmd --preview
```

Check monitor detection:

```powershell
tools\codex_muse_bridge\start_codex_muse.cmd --list-monitors
```

## No microphone signal

In **Windows Settings > Sound > Input**, select the newest
`Microphone (... - Muse Radio)` endpoint and check its level meter. Select the
same endpoint in Codex or Audacity. The firmware exposes the two differential
microphones as two real channels; it does not duplicate one mono channel.

After a USB descriptor update, Windows can keep an older numbered endpoint.
Reselect the newest Muse Radio device or remove stale entries in Device Manager.

## PTT starts but does not stop

The Volume encoder is push-to-talk, not a toggle. Hold it while speaking and
release it at the end. Confirm the bridge is running. Keep only one bridge
instance, because two processes can observe different HID transitions.

The bridge has a safety release for lost USB reports, but the normal release
must come from the physical button edge.

## Buttons do nothing

- run `START_CHATG_PET.cmd` and keep Codex Desktop open;
- verify `DIAGNOSTIC.cmd` identifies Muse Radio HID controls;
- use the dry-run preview to verify private F13-F20 reception:

  ```powershell
  tools\codex_muse_bridge\start_codex_muse.cmd --preview --dry-run-actions
  ```

Volume rotation is a standard media control and should work even when the
bridge is closed.

## Flash cannot find a COM port

The normal firmware intentionally exposes no serial console. Enter the ROM
bootloader:

1. hold BOOT;
2. tap and release RESET;
3. release BOOT;
4. wait for the Windows connection sound;
5. run `FLASH_FIRMWARE.cmd` again.

With several Espressif boards connected, specify the port:

```powershell
FLASH_FIRMWARE.cmd -Port COM19
```

## Installer cannot find Python

The installer normally uses `winget` to install Python 3.13 for the current
user. If `winget` is unavailable, install a 64-bit Python 3 version from
[python.org](https://www.python.org/downloads/windows/), reopen the extracted
project folder, and run `INSTALL_WINDOWS.cmd` again.

## Logs

The background bridge logs are:

- `tools/codex_muse_bridge/bridge.log`;
- `tools/codex_muse_bridge/bridge-error.log`.

For an interactive console, run
`tools/codex_muse_bridge/start_codex_muse.cmd` directly instead of the root
background launcher.
