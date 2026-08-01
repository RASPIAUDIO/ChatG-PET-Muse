# Commandes de la Muse Radio

## Mapping utilisateur

| Commande | Signal USB | Action Windows/Codex |
| --- | --- | --- |
| Encodeur Volume, rotation | Consumer Volume -/+ | Volume système |
| Encodeur Volume, appui maintenu | `F13` maintenu | `Ctrl+Shift+D` maintenu, démarrage PTT |
| Encodeur Volume, relâchement | relâchement de `F13` | relâchement de `Ctrl+Shift+D`, envoi PTT |
| Encodeur Station, rotation -/+ | `F19` / `F20` | tâche précédente / suivante |
| Encodeur Station, clic | `F14` | `Ctrl+Shift+P`, menu de commandes |
| Bouton 1, `sw0` | `F15` | `Ctrl+N`, nouvelle tâche |
| Bouton 2, `sw1` | `F16` | `Ctrl+Alt+N`, tâche rapide |
| Bouton 3, `sw2` | `F17` | `Ctrl+Shift+G`, ouvrir la revue |
| Bouton 4, `sw3` | `F18` | `Ctrl+Shift+V`, conversation vocale |

`F13` à `F20` sont des signaux privés entre le firmware et le bridge. Ils
évitent que la radio envoie directement des combinaisons qui pourraient agir
dans une autre application. Le bridge met Codex au premier plan, puis émet le
raccourci réel.

La rotation Volume utilise les touches multimédia USB standard et fonctionne
même sans bridge. Toutes les actions Codex exigent que
`START_CHATG_PET.cmd` soit lancé.

## Push-to-talk

Le PTT dépend des deux transitions physiques:

1. appui: `F13` reste enfoncé et le bridge maintient `Ctrl+Shift+D`;
2. parole: le microphone USB stéréo transmet les deux canaux;
3. relâchement: les touches sont relâchées, Codex arrête et envoie la dictée.

Un clic rapide n’est donc pas un interrupteur marche/arrêt. Il faut maintenir le
bouton pendant toute la phrase.

## Mapping matériel

| Élément | GPIO / entrée |
| --- | --- |
| Encodeur Station A / B | GPIO 6 / GPIO 7 |
| Encodeur Volume A / B | GPIO 42 / GPIO 3 |
| Clic encodeur Station | GPIO 45 |
| Clic encodeur Volume | GPIO 48 |
| Quatre boutons de façade | réseau résistif ADC sur GPIO 1 |

Les quatre références ADC logiques sont `sw0=1863`, `sw1=2355`, `sw2=486` et
`sw3=930`. L’ordre physique gauche-droite dépend de la façade/carte utilisée;
les noms `bouton 1` à `bouton 4` désignent donc l’ordre logique du firmware.
