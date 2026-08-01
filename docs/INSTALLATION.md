# Installation Windows de zéro

Cette procédure est destinée à une Muse Radio neuve ou à une nouvelle personne
qui n’a encore installé aucun outil de développement.

## Ce qu’il faut

- Windows 10 ou Windows 11, en 64 bits;
- Codex Desktop installé et connecté;
- le câble branché sur le port USB applicatif de la Muse Radio;
- Internet pour télécharger Python, Pillow et le pilote signé;
- les droits administrateur pour le pilote d’écran.

Il n’est pas nécessaire d’installer Visual Studio Code, PlatformIO ou Git pour
utiliser l’image précompilée.

## Étapes

1. Sur la page GitHub du projet, utilisez **Code > Download ZIP**.
2. Décompressez complètement l’archive dans un dossier normal. N’exécutez pas
   les scripts directement depuis l’aperçu du ZIP.
3. Branchez la Muse Radio et double-cliquez sur `INSTALL_WINDOWS.cmd`.
4. L’installateur recherche Python 3. S’il manque, il l’installe avec `winget`.
5. Il crée un environnement Python privé dans
   `tools/codex_muse_bridge/.venv` et y installe Pillow.
6. Si le firmware ChatG-PET n’est pas détecté, suivez l’instruction BOOT/RESET
   affichée à l’écran. L’image est vérifiée par SHA-256 avant le flash.
7. Acceptez la demande administrateur du pilote d’écran Espressif.
8. L’installateur passe Windows en mode **Étendre ces affichages**, crée un
   raccourci sur le Bureau et démarre le bridge en arrière-plan.

Le pilote signé utilisé est distribué par Espressif:
[xfz1986 USB Graphic](https://dl.espressif.com/AE/esp-iot-solution/xfz1986_usb_graphic_250224_rc_sign.exe).
Sur certaines installations de Windows 11, un pilote compatible peut déjà être
présent; l’installateur ne le relance alors pas. Windows 10 demande généralement
l’installation explicite.

La version actuellement distribuée possède une signature Authenticode valide
au nom de `Airspace Intelligent Technology (Changzhou) Co., Ltd.`.

## Choisir le son

Ouvrez **Paramètres > Système > Son**:

1. Dans **Sortie**, sélectionnez `Speakers (... - Muse Radio)`.
2. Dans **Entrée**, sélectionnez `Microphone (... - Muse Radio)`.
3. Parlez devant la radio et vérifiez que le vumètre d’entrée bouge.
4. Dans Codex Desktop, vérifiez que la dictée utilise ce microphone ou laissez
   Muse Radio comme entrée Windows par défaut.

Une mise à jour du descripteur USB peut faire apparaître un nouveau numéro de
périphérique. Dans ce cas, resélectionnez la nouvelle entrée Muse Radio dans
Codex ou Audacity.

## Affichage

Dans **Paramètres > Système > Affichage**:

- choisissez **Étendre ces affichages**;
- conservez l’écran Muse en 320 x 240, paysage;
- placez son rectangle à côté de l’écran principal.

Le bridge trouve automatiquement le petit écran secondaire. Il lit localement
l’animation et le texte visible du compagnon Codex installé; ces ressources ne
sont pas copiées dans ce dépôt.

## Démarrage suivant

Après un redémarrage de Windows, ouvrez Codex Desktop, puis double-cliquez sur
**Start ChatG-PET Muse** sur le Bureau. Le bridge écrit ses journaux dans:

- `tools/codex_muse_bridge/bridge.log`;
- `tools/codex_muse_bridge/bridge-error.log`.

Pour réinstaller uniquement le firmware, utilisez `FLASH_FIRMWARE.cmd`. Pour
contrôler l’installation, utilisez `DIAGNOSTIC.cmd`.
