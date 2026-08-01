# ChatG-PET Muse

ChatG-PET transforme une **Muse Radio** en périphérique USB pour Codex Desktop:

- écran secondaire 320 x 240 affichant le personnage et sa bulle;
- sortie audio USB stéréo;
- microphone USB stéréo issu des deux microphones différentiels;
- boutons physiques pour la dictée PTT et les actions Codex.

Tout passe par le câble USB. Ce projet n’utilise ni Wi-Fi, ni mot de passe, ni
serveur web.

## Installation rapide sous Windows

Prérequis: Windows 10 ou Windows 11, Codex Desktop installé, une connexion
Internet pendant la première installation et un compte administrateur pour le
pilote d’écran.

1. Téléchargez ce dépôt avec **Code > Download ZIP**, puis décompressez-le.
2. Branchez le port USB applicatif de la Muse Radio.
3. Double-cliquez sur `INSTALL_WINDOWS.cmd`.
4. Si le programme le demande, maintenez **BOOT**, appuyez brièvement sur
   **RESET**, relâchez **RESET**, puis relâchez **BOOT**.
5. Acceptez l’installation du pilote d’écran Espressif.
6. Dans **Paramètres Windows > Système > Son**, choisissez `Muse Radio` comme
   sortie et comme entrée.
7. Ouvrez Codex Desktop, puis le raccourci **Start ChatG-PET Muse** créé sur le
   Bureau.

L’installateur utilise l’image vérifiée
[`firmware/chatg-pet-muse.factory.bin`](firmware/chatg-pet-muse.factory.bin).
Il installe uniquement les dépendances locales nécessaires au bridge. Pour une
procédure illustrée et les cas particuliers, consultez
[`docs/INSTALLATION.md`](docs/INSTALLATION.md).

## Mapping des boutons

| Commande Muse Radio | Action |
| --- | --- |
| Tourner l’encodeur **Volume** | Volume Windows - / + |
| Maintenir l’encodeur **Volume** | Démarrer la dictée PTT |
| Relâcher l’encodeur **Volume** | Arrêter et envoyer la dictée |
| Tourner l’encodeur **Station** | Tâche Codex précédente / suivante |
| Appuyer sur l’encodeur **Station** | Menu de commandes Codex |
| Bouton de façade 1 (`sw0`) | Nouvelle tâche |
| Bouton de façade 2 (`sw1`) | Tâche rapide |
| Bouton de façade 3 (`sw2`) | Ouvrir la revue |
| Bouton de façade 4 (`sw3`) | Conversation vocale |

Les numéros 1 à 4 correspondent à l’ordre logique `sw0` à `sw3` du matériel.
Selon la façade utilisée, ne déduisez pas l’ordre gauche-droite sans vérifier
les marquages. Le détail des raccourcis et des GPIO est dans
[`docs/CONTROLS.md`](docs/CONTROLS.md).

## Utilisation quotidienne

Le bridge doit tourner pour l’écran et les actions Codex. Il démarre avec le
raccourci du Bureau ou avec `START_CHATG_PET.cmd`. Le réglage de volume reste
un contrôle multimédia Windows standard.

Pour dicter, attendez que Codex soit disponible, maintenez l’encodeur Volume,
parlez, puis relâchez-le. Le bridge maintient `Ctrl+Shift+D` exactement pendant
la durée de l’appui physique.

En cas de problème, lancez `DIAGNOSTIC.cmd`, puis consultez
[`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

## Développement

Le dépôt contient le firmware, le composant USB et le bridge Windows. Pour
compiler une nouvelle image complète, double-cliquez sur
`BUILD_FIRMWARE.cmd`, ou exécutez:

```powershell
pio run -e chatg_pet_muse
```

La configuration épingle les versions du framework Arduino ESP32 et de la
plateforme. Les détails sont dans [`docs/BUILD.md`](docs/BUILD.md).

## Contenu du dépôt

- `firmware/`: image complète prête à flasher à l’adresse `0x0` et checksum;
- `RadioV01/`: application embarquée Muse Radio;
- `components/`: périphérique USB composite écran/audio/micro/HID;
- `tools/codex_muse_bridge/`: bridge local entre Muse Radio et Codex Desktop;
- `scripts/`: installation, flash, démarrage, compilation et diagnostic.

Le pilote d’écran n’est pas redistribué dans ce dépôt. L’installateur télécharge
l’exécutable distribué par Espressif et vérifie sa signature Authenticode avant
de le lancer.
Consultez [`NOTICE.md`](NOTICE.md) pour les attributions.
