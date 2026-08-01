# Dépannage

Commencez par lancer `DIAGNOSTIC.cmd`. Il vérifie le périphérique USB principal,
le pilote d’écran, les endpoints audio, le HID et le bridge.

## Aucun écran secondaire

1. Vérifiez que la radio apparaît comme périphérique `303A:2986`.
2. Relancez `INSTALL_WINDOWS.cmd -SkipFlash` pour installer uniquement les
   éléments Windows manquants.
3. Dans les paramètres d’affichage, choisissez **Étendre ces affichages**.
4. Débranchez puis rebranchez le câble applicatif.

Le pilote est distribué par Espressif et possède une signature Authenticode
valide. N’activez pas le mode de test de signature Windows pour cette version.

## Le personnage ne bouge pas

- ouvrez Codex Desktop et son compagnon sur l’écran principal;
- lancez `START_CHATG_PET.cmd`;
- vérifiez `tools/codex_muse_bridge/bridge-error.log`;
- fermez une ancienne instance du bridge avant de relancer le script.

Pour voir le rendu sans écran Muse:

```powershell
tools\codex_muse_bridge\start_codex_muse.cmd --preview
```

## Aucun microphone

Dans **Paramètres Windows > Son > Entrée**, sélectionnez la nouvelle entrée
`Microphone (... - Muse Radio)`. Vérifiez son vumètre, puis faites le même choix
dans Audacity ou Codex. Les deux microphones différentiels sont exposés comme
deux canaux réels; le firmware ne duplique pas un canal mono.

Si une ancienne entrée Muse Radio reste mémorisée, supprimez-la dans le
Gestionnaire de périphériques ou resélectionnez l’entrée portant le numéro le
plus récent.

## Le bouton lance mais n’arrête pas la dictée

Le bouton Volume est un PTT: maintenez-le pendant la parole et relâchez-le à la
fin. Vérifiez que le bridge tourne. Un `F13` perdu est relâché automatiquement,
mais une autre instance du bridge peut intercepter le mauvais état; conservez
une seule instance.

## Le flash ne trouve aucun COM

Le firmware normal n’expose volontairement pas de console série. Le COM
n’apparaît qu’en bootloader:

1. maintenez BOOT;
2. appuyez puis relâchez RESET;
3. relâchez BOOT;
4. attendez le son de connexion Windows;
5. relancez `FLASH_FIRMWARE.cmd`.

Avec plusieurs cartes Espressif branchées, précisez le port:

```powershell
FLASH_FIRMWARE.cmd -Port COM19
```

## Réinstallation partielle

```powershell
INSTALL_WINDOWS.cmd -SkipFlash
INSTALL_WINDOWS.cmd -SkipDriver
INSTALL_WINDOWS.cmd -SkipFlash -SkipDriver
```

Ces options servent respectivement à conserver le firmware, conserver le
pilote, ou réinstaller seulement le bridge et le raccourci.
