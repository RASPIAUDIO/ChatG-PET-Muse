# Codex Muse Bridge

This Windows companion places the Codex Desktop pet on the Muse Radio screen.
Its default `native` mode moves Codex's one real floating pet window onto the
Muse display. It does not capture, reconstruct, or render a second pet.

## Start

1. Install the Muse USB display driver and select **Extend these displays** in
   Windows display settings.
2. Connect the Muse Radio application USB port.
3. Run `INSTALL_WINDOWS.cmd` once.

The installer creates the Python environment, installs Pillow and the Windows
media-session projections, and registers
the per-user **ChatG-PET Muse Bridge** scheduled task. The task starts at logon
with the interactive Windows token; a bridge launched over SSH or as a service
cannot draw on the signed-in desktop. `START_CHATG_PET.cmd` remains available
to repair the task registration and force a restart.

The bridge automatically selects a secondary 320x240 monitor and publishes a
heartbeat in `bridge-status.json`. In native mode it identifies only the
floating `Codex` Chromium window owned by `ChatGPT.exe`, then repositions that
HWND without resizing it, activating it, or taking keyboard focus. Main-window
taskbar/frame traits are explicitly rejected. A black Tk window is kept behind
the pet even if it is non-topmost, and handles the Muse controls.
No pet sprites, local task parser, local animation clock, or locally generated
Live Orb is started in this mode.

Because the surface itself belongs to Codex, the animated pet, activity bubble,
pet selection changes, button feedback, and Live Orb on the Muse are exactly
the same output that Codex produces. There is no second character left on the
primary display and no animation to synchronize. Keep the bridge open to use
the Muse buttons with Codex. It captures private `F13` through `F20` signals,
brings Codex Desktop to the foreground, and only then sends the real Codex
shortcut. The reserved signals do nothing in other applications when the
bridge is closed.

The recommended Codex pet width for the 320x240 screen is 136 px. The bridge
reads `[desktop].avatar-overlay-mascot-width-px` from Codex's `config.toml`,
computes the matching native aspect ratio, centres the pet horizontally, and
raises it by a net 26 px on the 240 px display. It uses one focus-free native
nudge and lets Codex persist its own anchor; it never resizes the HWND or edits
the global-state file. The operation is idempotent across bridge restarts and
is repeated after Codex recreates its pet window.

Do not use **Tuck Away Pet** when you want the pet on the Muse. Tucking the
native pet makes the Muse intentionally stay black and reports
`waiting_reason: "pet_hidden"`; the bridge never forces a hidden pet to appear.
Choose **Wake Pet** in Codex (or use `/pet`) and the same window is transferred
to the Muse on the next poll. If Windows animation effects are disabled, Codex
honours reduced motion and the native pet is intentionally static; the doctor
reports this setting.

The bridge can be started before the Muse is connected. If the application USB
cable is unplugged, it withdraws the black background and stops constraining
the Codex HWND, allowing Windows/Codex to return the pet to the PC. After
reconnection it recreates the background and automatically transfers the
current native pet to the Muse. It polls display topology, Codex restarts, and
HWND recreation every 500 ms, so no bridge restart is needed.

In native mode, `ready` means both the 320x240 black background and the visible
Codex HWND are contained by the Muse monitor. `frame_count` remains `0` because
the bridge produces no image. The status also exposes `display_mode`,
`output_ready`, `waiting_reason`, `animations_enabled`, and a `native_overlay`
object with visibility, PID/HWND, coordinates, `on_muse`, `pet_size_px`, and
the current/target native anchors. Expected waiting reasons are `muse_missing`,
`pet_hidden`, `codex_not_running`, and `relocating`.

Native mode requires the real Muse display and the real Codex pet. To test one
of the historical renderers without the Muse screen, select it explicitly:

```powershell
start_codex_muse.cmd --display-mode independent --preview
```

To verify button reception without changing anything in Codex:

```powershell
start_codex_muse.cmd --display-mode independent --preview --dry-run-actions
```

To inspect the monitor numbers or select one explicitly:

```powershell
start_codex_muse.cmd --list-monitors
start_codex_muse.cmd --monitor 1
```

`--display-mode native` is the default. The two historical modes remain only
for explicit diagnostics or rollback:

- `--display-mode independent` loads Codex pet sprites and runs the bridge's
  own state, bubble, animation, and Live Orb renderer;
- `--display-mode screen-mirror` captures a reconstruction of the visible
  floating overlay. It depends on that window remaining visible on the PC and
  is not pixel-exact.

`--overlay-mirror` remains an alias for `--display-mode screen-mirror`, and
`--no-overlay-mirror` remains an alias for `--display-mode independent`.
The optional `--state-file path.txt`, `--state`, `--no-auto-state`, and preview
keys `1` to `5` apply only to the legacy renderers. `--preview` therefore
requires `independent` or `screen-mirror` explicitly.

## Muse controls

| Muse control | Codex action |
| --- | --- |
| Volume encoder turn | Windows volume down/up |
| Hold volume encoder | Push-to-talk dictation |
| Station encoder turn | Previous/next chat |
| Station encoder press | Command menu |
| Analog button 1 | New chat |
| Analog button 2 | Quick chat |
| Analog button 3 | Open review |
| Analog button 4 | Voice chat |

The volume encoder uses standard Windows media keys and works without the
bridge. Every Codex action in the table requires the bridge to be running.

Dictation starts only while Codex is idle. Press and hold the volume encoder
while speaking, then release it to stop recording and submit the transcript.
The bridge holds `Ctrl+Shift+D` down for exactly the physical button duration.

By default, push-to-talk and Live voice pause a playing Deezer session through
Windows GSMTC. The controller records the exact session only after a successful
pause and resumes it only when both voice modes are inactive and that same
session is still paused. It never sends the global Play/Pause toggle. A named
Deezer app is preferred; browser playback is controlled only when exactly one
non-Codex media session is playing. Use `--no-pause-media` to disable this
behavior. This requires Windows 10 version 1809 or newer, or Windows 11.

This edge-based behavior follows
[OpenMicro](https://github.com/stephenleo/OpenMicro), which holds the Codex
shortcut between controller press and release. The
[Codex Micro Stream Deck emulator](https://github.com/mpociot/codex-micro-stream-deck-emulator)
also confirms that the native device protocol sends separate microphone
`PRESS` and `RELEASE` actions. This bridge keeps the Muse composite USB identity
unchanged so the existing display driver, USB audio, and microphone continue to
work; it translates the Muse's held `F13` signal on Windows instead.

For Audacity, select the current `Microphone (...- Muse Radio)` device with
either the Windows WASAPI or MME host. Firmware descriptor updates create a
new numbered Windows device, so reselect it if Audacity kept an older Muse
Radio entry.
