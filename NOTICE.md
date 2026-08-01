# Attribution

ChatG-PET Muse is derived from Muse Radio work published in
[RASPIAUDIO/MuseRadio-DEMO](https://github.com/RASPIAUDIO/MuseRadio-DEMO) and
uses the hardware conventions from
[RASPIAUDIO/Muse_library](https://github.com/RASPIAUDIO/Muse_library).

The USB display device and Windows driver path follow Espressif's USB Extend
Screen example. The driver binary is not redistributed in this repository; the
installer downloads the signed version from Espressif's server.

The bridge's push-to-talk behavior follows the press/release model documented
by [OpenMicro](https://github.com/stephenleo/OpenMicro) and confirmed by
[codex-micro-stream-deck-emulator](https://github.com/mpociot/codex-micro-stream-deck-emulator).

The Codex pet image and OpenAI resources are not included in this repository.
The bridge reads them locally from the installed Codex Desktop application.

Third-party libraries retained under `libraries/` and `components/` remain
subject to their respective licenses and notices.
