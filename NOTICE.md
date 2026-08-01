# Attributions

ChatG-PET Muse est dérivé du travail Muse Radio publié dans
[RASPIAUDIO/MuseRadio-DEMO](https://github.com/RASPIAUDIO/MuseRadio-DEMO) et
utilise les conventions matérielles de
[RASPIAUDIO/Muse_library](https://github.com/RASPIAUDIO/Muse_library).

Le périphérique d’écran USB et son pilote Windows suivent l’exemple USB Extend
Screen d’Espressif. Le pilote binaire n’est pas redistribué ici; l’installateur
télécharge la version signée depuis le serveur Espressif.

Le comportement push-to-talk du bridge s’appuie sur le modèle appui/relâchement
documenté par [OpenMicro](https://github.com/stephenleo/OpenMicro) et confirmé
par le projet
[codex-micro-stream-deck-emulator](https://github.com/mpociot/codex-micro-stream-deck-emulator).

L’image du compagnon Codex et les ressources OpenAI ne sont pas incluses dans
ce dépôt. Le bridge les lit localement depuis l’application Codex Desktop déjà
installée.

Les bibliothèques tierces conservées dans `libraries/` et `components/` restent
soumises à leurs licences et avis respectifs.
