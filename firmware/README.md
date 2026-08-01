# Prebuilt firmware

`chatg-pet-muse.factory.bin` is a complete ESP32-S3 image for flash address
`0x0`. `FLASH_FIRMWARE.cmd` verifies it against
`chatg-pet-muse.factory.sha256` before writing anything.

The factory image contains the bootloader, partition table, OTA boot
application, and main firmware at their correct offsets. Do not flash this file
at `0x10000`; that address is only for an application-only image.

Validate it manually with:

```powershell
python -m esptool image-info firmware/chatg-pet-muse.factory.bin
```
