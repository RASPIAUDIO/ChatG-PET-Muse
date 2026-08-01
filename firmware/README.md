# Firmware précompilé

`chatg-pet-muse.factory.bin` est une image ESP32-S3 complète à écrire à
l’adresse `0x0`. `FLASH_FIRMWARE.cmd` vérifie d’abord sa somme SHA-256 avec
`chatg-pet-muse.factory.sha256`.

Ne flashez pas cette image à `0x10000`: cette adresse est réservée à une image
d’application seule.
