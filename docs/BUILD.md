# Compiler et publier le firmware

La compilation n’est pas nécessaire pour une installation normale. Le dossier
`firmware/` contient déjà une image complète prête à flasher.

## Compilation automatique

Sous Windows, double-cliquez sur `BUILD_FIRMWARE.cmd`. Le script:

1. utilise PlatformIO s’il est déjà installé;
2. sinon crée `.venv-build` et installe PlatformIO Core 6.1.19;
3. compile l’environnement `chatg_pet_muse`;
4. copie l’image complète dans `firmware/chatg-pet-muse.factory.bin`;
5. recalcule `firmware/chatg-pet-muse.factory.sha256`.

La première compilation télécharge le framework et compile l’ensemble hybride
Arduino + ESP-IDF. Selon la machine et l’analyse antivirus Windows, elle peut
prendre de trente minutes à plusieurs heures. Les compilations suivantes
réutilisent le cache `.pio` et sont beaucoup plus rapides.

## Commande PlatformIO

```powershell
pio run -e chatg_pet_muse
```

Les sorties principales sont:

- `.pio/build/chatg_pet_muse/firmware.bin`: application seule;
- `.pio/build/chatg_pet_muse/firmware.factory.bin`: bootloader, table de
  partitions, application OTA et application principale fusionnés.

Utilisez toujours l’image `factory` avec `FLASH_FIRMWARE.cmd`, car ce script
écrit à l’adresse `0x0`.

## Versions épinglées

- pioarduino `platform-espressif32` 55.03.38;
- Arduino ESP32 3.3.8;
- ESP32-S3, flash 8 Mo, PSRAM OPI 8 Mo;
- PlatformIO Core 6.1.19 dans l’environnement local créé par le script.

Le profil active uniquement l’écran USB, les haut-parleurs, le microphone
stéréo, le HID et l’intégration Codex. Les fonctions radio Wi-Fi, Spotify et
AirPlay du projet historique restent désactivées.

## Flash manuel

Placez la carte en mode BOOT/RESET, puis utilisez par exemple:

```powershell
python -m esptool --chip esp32s3 --port COM19 --baud 921600 --before no-reset --after hard-reset write-flash 0x0 firmware/chatg-pet-muse.factory.bin
```

Le script `FLASH_FIRMWARE.cmd` est préférable: il détecte le port et refuse de
flasher si le checksum ne correspond pas.
