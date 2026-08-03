# Muse Radio controls

## User mapping

| Physical control | Private USB signal | Windows/Codex action |
| --- | --- | --- |
| Volume encoder rotation | Consumer Volume -/+ | System volume |
| Hold Volume encoder | hold `F13` | hold `Ctrl+Shift+D`, start PTT |
| Release Volume encoder | release `F13` | release `Ctrl+Shift+D`, submit PTT |
| Station encoder rotation -/+ | `F19` / `F20` | previous/next task |
| Station encoder press | `F14` | `Ctrl+Shift+P`, command menu |
| Button 1, `sw0` | `F15` | `Ctrl+N`, new task |
| Button 2, `sw1` | `F16` | `Ctrl+Alt+N`, quick task |
| Button 3, `sw2` | `F17` | `Ctrl+Shift+G`, open review |
| Button 4, `sw3` | `F18` | `Ctrl+Shift+V`, voice conversation |

`F13` through `F20` are private signals between the firmware and the Windows
bridge. The firmware does not send Codex shortcuts directly, which prevents a
Muse button from acting in an unrelated application. The bridge receives the
private signal, focuses Codex Desktop, and then emits the real shortcut.

Volume rotation uses standard USB consumer media keys and works without the
bridge. Every Codex-specific action requires `START_CHATG_PET.cmd` to be
running.

## Push-to-talk behavior

PTT depends on both physical edges:

1. press: the firmware holds `F13` and the bridge holds `Ctrl+Shift+D`;
2. the bridge pauses the safe, identifiable Windows media session that was
   playing (for example Deezer);
3. speech: the USB microphone streams two real stereo channels;
4. release: both keys are released, so Codex stops and submits dictation;
5. the bridge resumes only the exact session it paused, provided it is still
   paused and no Live voice conversation remains active.

The Volume encoder press is not a toggle. Keep it held for the complete spoken
phrase and release it at the end.

Button 4 uses the same media lifecycle for Live voice: audio stays paused for
the complete confirmed Live session. Dictation and Live can overlap without an
early resume. The bridge uses the Windows media-session API, never a blind
Play/Pause key, so media that was already paused is not accidentally started.
If several non-Codex browser sessions are playing and Deezer cannot be
identified uniquely, media control is skipped for safety.

## Hardware mapping

| Element | GPIO or input |
| --- | --- |
| Station encoder A / B | GPIO 6 / GPIO 7 |
| Volume encoder A / B | GPIO 42 / GPIO 3 |
| Station encoder press | GPIO 45 |
| Volume encoder press | GPIO 48 |
| Four front buttons | resistor ladder ADC on GPIO 1 |

The logical ADC reference values are `sw0=1863`, `sw1=2355`, `sw2=486`, and
`sw3=930`. The physical left-to-right order can depend on the radio front panel,
so button numbers in this project always mean the firmware's logical order.

## Debouncing and recovery

Firmware digital and ADC controls use a 35 ms debounce interval. PTT state is
retried until the USB HID report is accepted. The bridge also has safety
releases for a lost USB release report, so a disconnected radio cannot leave a
shortcut held indefinitely.
