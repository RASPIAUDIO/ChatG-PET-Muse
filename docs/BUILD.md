# Build and package the firmware

Building is not required for normal installation. The `firmware/` directory
already contains a complete image that can be flashed at address `0x0`.

## Automated Windows build

Double-click `BUILD_FIRMWARE.cmd`. The script:

1. uses an installed PlatformIO command if available;
2. otherwise creates `.venv-build` and installs PlatformIO Core 6.1.19;
3. builds the `chatg_pet_muse` environment;
4. copies the combined image to `firmware/chatg-pet-muse.factory.bin`;
5. updates `firmware/chatg-pet-muse.factory.sha256`.

The first build downloads the toolchain and compiles a hybrid Arduino +
ESP-IDF application. It can take from 30 minutes to several hours depending on
CPU, storage, and real-time antivirus scanning. Later builds reuse `.pio` and
are normally faster.

## PlatformIO command

```powershell
pio run -e chatg_pet_muse
```

The main outputs are:

- `.pio/build/chatg_pet_muse/firmware.bin`: application-only image;
- `.pio/build/chatg_pet_muse/firmware.factory.bin`: bootloader, partition table,
  OTA boot application, and main application combined at their flash offsets.

Use the factory image with `FLASH_FIRMWARE.cmd`, because the script writes at
address `0x0`.

## Pinned build versions

- pioarduino `platform-espressif32` 55.03.38;
- Arduino ESP32 3.3.8;
- ESP-IDF 5.5.4 supplied by that platform;
- PlatformIO Core 6.1.19 in the script-managed environment;
- esptool 5.2.0 for flashing;
- ESP32-S3, 8 MB flash, 8 MB OPI PSRAM.

`platformio.ini`, `dependencies.lock`, `sdkconfig.defaults`, and
`sdkconfig.chatg_pet_muse` are committed so another machine can reproduce the
same profile. The platform and Arduino framework downloads are pinned to exact
release URLs.

## Why the build is currently large

The firmware is derived from the full Muse Radio application and uses the
hybrid Arduino + ESP-IDF build. ESP-IDF currently reports `Minimal build: OFF`.
The main sketch still includes historical network, WebServer, radio, Spotify,
and AirPlay headers even though the ChatG-PET runtime flags disable those
features. Dependency discovery therefore scans dozens of libraries and a clean
build compiles roughly 1,500 translation units.

This is a build-time cost, not an installation-time cost. New users flash the
prebuilt image and do not compile anything.

## Safe ways to speed up development builds

1. Keep the `.pio` directory between builds. Deleting it forces a complete
   rebuild.
2. Increase parallel jobs only when the machine has enough RAM, for example:

   ```powershell
   pio run -e chatg_pet_muse -j 8
   ```

3. On a trusted development machine, consider a narrow Microsoft Defender
   exclusion for this repository and the user's `.platformio` package/cache
   directory. Do not exclude the complete drive.
4. Build on a fast local SSD and avoid a synchronized or network directory.
5. For a future optimization, move the ChatG-PET USB path to a dedicated
   minimal application, filter all radio/network sources from CMake, and define
   the smallest explicit ESP-IDF component set. Validate USB display, UAC input
   and output, HID, and microphone stereo after that refactor.

The current release deliberately keeps the proven full source path. A minimal
build refactor should be a separate change, not mixed into a firmware release.

## Manual flash

Enter BOOT/RESET mode and run, for example:

```powershell
python -m esptool --chip esp32s3 --port COM19 --baud 921600 --before no-reset --after hard-reset write-flash 0x0 firmware/chatg-pet-muse.factory.bin
```

`FLASH_FIRMWARE.cmd` is preferred because it detects the bootloader port and
refuses to flash if the SHA-256 checksum does not match.
