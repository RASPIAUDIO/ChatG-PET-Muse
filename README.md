# ChatPET

ChatPET turns a **Muse Radio** into a single USB peripheral for Codex
Desktop:

- a 320 x 240 secondary display for the Codex pet and activity bubble;
- stereo USB speaker output;
- stereo USB microphone input from the two differential microphones;
- physical controls for push-to-talk dictation and Codex actions.

Everything uses the application USB cable. This firmware does not require
Wi-Fi, a Wi-Fi password, or a web server.

[![Watch the ChatG-PET Muse demo on YouTube](docs/images/codex-pet-on-muse.png)](https://www.youtube.com/watch?v=q2AYM-JnCNc)

*▶ Click the photo to watch the ChatG-PET Muse demo on YouTube.*

**macOS support is on the way — as soon as I can get access to my wife's Mac.**

## Quick Windows installation

Requirements: Windows 10 or Windows 11, Codex Desktop already installed, an
Internet connection for the first installation, and administrator access for
the display driver.

1. Download this repository with **Code > Download ZIP** and extract it fully.
2. Connect the Muse Radio application USB port.
3. Double-click `INSTALL_WINDOWS.cmd`.
4. If prompted, hold **BOOT**, tap and release **RESET**, then release **BOOT**.
5. Accept the signed USB display driver installation.
6. In **Windows Settings > System > Sound**, select `Muse Radio` for both
   output and input.
7. Open Codex Desktop, then use the **Start ChatPET** shortcut created
   on the Desktop.
8. In Codex, choose **Wake Pet** if the pet is hidden. The bridge moves that
   single native pet window to the Muse automatically.

The installer uses the checksummed factory image in
[`firmware/chatpet.factory.bin`](firmware/chatpet.factory.bin).
It does not require Git, Visual Studio Code, or PlatformIO. See
[`docs/INSTALLATION.md`](docs/INSTALLATION.md) for the complete new-machine
procedure.

## Muse Radio controls

| Muse Radio control | Action |
| --- | --- |
| Turn the **Volume** encoder | Windows volume down/up |
| Hold the **Volume** encoder | Start push-to-talk dictation |
| Release the **Volume** encoder | Stop and submit dictation |
| Turn the **Station** encoder | Previous/next Codex task |
| Press the **Station** encoder | Open the Codex command menu |
| Front button 1 (`sw0`) | New task |
| Front button 2 (`sw1`) | Quick task |
| Front button 3 (`sw2`) | Open review |
| Front button 4 (`sw3`) | Voice conversation |

Buttons 1 through 4 are the firmware's logical `sw0` through `sw3` order.
Do not infer a left-to-right order without checking the labels on the specific
front panel. See [`docs/CONTROLS.md`](docs/CONTROLS.md) for USB signals,
shortcuts, and GPIO assignments.

## Daily use

The installer registers the Windows bridge to start in the interactive desktop
session at logon. The Desktop shortcut or `START_CHATPET.cmd` can repair or
restart it. The volume encoder uses standard USB media keys and continues to
control Windows volume without the bridge.

The default `native` mode moves Codex's real floating pet window onto the
standard 320 x 240 extended Muse display. It does not render a copy, so the
pet, activity bubble, and Live Orb remain synchronized and no second pet stays
on the PC. **Tuck Away Pet** hides that only window and intentionally leaves
the Muse black; choose **Wake Pet** to bring it back.

For the Muse layout, a native pet width of 136 px gives a larger character
while leaving room for its activity bubble. The bridge reads Codex's official
pet-size setting, centres it horizontally, and raises it by a net 26 px on the
240 px display (a 15% lift with a 10 px visual correction). It does this without
resizing or re-rendering the native surface.

For dictation, wait until Codex is ready, hold the Volume encoder while
speaking, then release it. The bridge holds `Ctrl+Shift+D` for exactly the
physical press duration.

On supported Windows 10 and Windows 11 systems, starting Muse push-to-talk or
the Live voice conversation also pauses a playing Deezer media session. The
bridge remembers the exact Windows media session it successfully paused and
resumes it only after the last voice mode ends, and only if that same session
is still paused. Already-paused or manually stopped media is never started.
For Deezer in a browser, the bridge acts only when it is the sole non-Codex
playing session; ambiguous browser playback is left untouched. Start with
`--no-pause-media` to opt out.

Run `DIAGNOSTIC.cmd` if the display, microphone, speakers, or controls do not
work. Detailed checks are in [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

## Development

The repository contains the complete firmware source, modified USB component,
vendored build libraries, Windows bridge, tests, installer, and reproducible
build configuration. Build a new factory image with `BUILD_FIRMWARE.cmd` or:

```powershell
pio run -e chatpet
```

The first hybrid Arduino + ESP-IDF build is large and can take a long time on
Windows. See [`docs/BUILD.md`](docs/BUILD.md) for pinned versions and build
performance guidance, and [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for a
technical handoff.

## Repository layout

- `firmware/`: full image for flash address `0x0` and its SHA-256 checksum;
- `RadioV01/`: Muse Radio application firmware;
- `components/`: modified composite USB display/audio/microphone/HID device;
- `libraries/`: vendored build dependencies and their licenses;
- `tools/codex_muse_bridge/`: local Windows bridge for Codex Desktop;
- `scripts/`: install, flash, start, build, and diagnostic automation;
- `docs/`: installation, controls, build, architecture, and troubleshooting.

The display driver is not redistributed in this repository. The installer
downloads it from Espressif and validates its Authenticode signature before
launching it. See [`NOTICE.md`](NOTICE.md) for attribution.
