# WT Leak Tracker

Application GTK 4 / libadwaita pour suivre les véhicules War Thunder repérés dans les fichiers du jeu et les leaks communautaires.

## Fonctionnalités

- Synchronisation avec [gszabi99](https://gszabi99.github.io/).
- Flux communautaire JSON activé par défaut : [leaks_feed.json](https://raw.githubusercontent.com/pixtolero/wt-leeks/main/leaks_feed.json).
- Ajout manuel de leaks et de captures d'écran.
- Recherche et filtres par catégorie, statut et nation.
- Historique et détection des véhicules entrés en jeu.
- Interface anglaise et française.

## Prérequis

Linux, Python 3.10+, GTK 4, libadwaita et PyGObject.
Dépendances Python : `requests` et `beautifulsoup4`.

## Installation

Depuis la racine d'une copie du dépôt :

```bash
chmod +x install.sh
./install.sh
```

Le script installe les dépendances système sur les distributions utilisant apt, dnf ou pacman, puis installe l'application dans le profil utilisateur. Lance ensuite **WT Leak Tracker** depuis le menu des applications.

Lancement manuel :

```bash
python3 ~/.local/share/wt-leak-tracker/app/wt_leak_tracker.py
```

## Commandes

```bash
python3 wt_leak_tracker.py --sync
python3 wt_leak_tracker.py --lang fr
python3 wt_leak_tracker.py --feed-url "https://raw.githubusercontent.com/pixtolero/wt-leeks/main/leaks_feed.json"
```

## Données

Base SQLite, captures et préférences : `~/.local/share/wt-leak-tracker/`.
Pour changer l'emplacement, définir `WT_LEAK_TRACKER_HOME`.

## Flux communautaire

Les entrées du flux sont des signalements communautaires non officiels. Elles peuvent être incomplètes, retardées ou erronées et ne constituent pas des confirmations de Gaijin.

## Désinstallation

```bash
rm -f ~/.local/share/applications/io.github.pixto.WTLeakTracker.desktop
rm -f ~/.local/share/icons/hicolor/scalable/apps/io.github.pixto.WTLeakTracker.svg
rm -rf ~/.local/share/wt-leak-tracker/app
```

Les données utilisateur ne sont pas supprimées automatiquement. Pour les effacer aussi, supprimer `~/.local/share/wt-leak-tracker/`.

## Licence

MIT — voir [LICENSE](LICENSE).
