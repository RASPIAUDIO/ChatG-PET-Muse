# Codex Muse Bridge

This Windows companion displays the Codex Desktop pet on the Muse Radio screen.
It reads the pet image from the installed Codex app at runtime; the OpenAI image
is not copied into this repository.

## Start

1. Install the Muse USB display driver and select **Extend these displays** in
   Windows display settings.
2. Connect the Muse Radio application USB port.
3. Double-click `start_codex_muse.cmd`.

The first start creates a local Python environment and installs Pillow. The
bridge automatically selects a secondary 320x240 monitor. Press `Esc` to close
the pet window. By default, it renders independently from the newest local Codex
task and displays the latest visible assistant message in the bubble. This lets
you use **Codex Settings > Personalization > Pets > Tuck Away Pet** so the pet
appears only on the Muse display. Changing the selected pet in Codex settings
still updates the Muse automatically; every built-in pet shipped with the
installed app is supported. Reasoning and tool output are never shown. Keep the
bridge open to use the Muse buttons with Codex. It captures private
`F13` through `F20` signals, brings Codex Desktop to the
foreground, and only then sends the real Codex shortcut. The reserved signals
do nothing in other applications when the bridge is closed.

The bridge can be started before the Muse is connected. If the application USB
cable is unplugged, the bridge stays running and hides its window instead of
letting Windows move or resize it on the primary display. After reconnection it
automatically finds the Muse again and restores the window at exactly 320x240;
there is no need to restart the bridge.

To test without the Muse screen:

```powershell
start_codex_muse.cmd --preview
```

To verify button reception without changing anything in Codex:

```powershell
start_codex_muse.cmd --preview --dry-run-actions
```

To inspect the monitor numbers or select one explicitly:

```powershell
start_codex_muse.cmd --list-monitors
start_codex_muse.cmd --monitor 1
```

Use `--overlay-mirror` only if you want to copy the exact visible floating pet
and activity bubble from the primary screen. That mode requires the Codex pet
window to remain open on the primary screen.

The optional `--state-file path.txt` argument disables automatic activity and reads
`idle`, `running`, `waiting`, `review`, `failed`, or `waving` from a text file.
Use `--no-auto-state` to keep a fixed `--state`. The legacy
`--no-overlay-mirror` option explicitly selects the default independent mode.
In preview mode, keys `1` to `5` select test states for five seconds.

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
