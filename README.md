# WT Leaks Tracker

A GTK 4 / libadwaita desktop application for tracking War Thunder vehicles found in game files and community leak reports.

## Features

- Synchronize vehicle data with [gszabi99](https://gszabi99.github.io/).
- Community JSON feed enabled by default: [leaks_feed.json](https://raw.githubusercontent.com/pixtolero/wt-leeks/main/leaks_feed.json).
- Manually add leak reports and screenshots.
- Search and filter by category, status, and nation.
- Keep a timestamped history of status transitions, including previous and new statuses.
- Review possible WT Vehicles API matches and confirm or reject them before a leak is marked in game.
- Export a dated snapshot of the current leak status as Markdown or PDF.
- Cross-check newly added vehicle identifiers against the [WT Vehicles API](https://wtvehiclesapi.duckdns.org/docs/) and record the patch version when available.
- Localized interface: English, French, Spanish, German, Russian, and Italian.

## Screenshots

| Main window | Vehicle detail |
| --- | --- |
| ![Main window with search and status filters](screenshots/main-window.png) | ![Vehicle detail with in-game render](screenshots/vehicle-detail.png) |

![Tracking information and activity history](screenshots/history.png)

## Requirements

Linux, Python 3.10+, GTK 4, libadwaita, and PyGObject.
Python dependencies: `requests`, `beautifulsoup4`, and `reportlab` (for PDF reports).

## Installation

Clone the repository and run the installer from its root directory:

```bash
git clone https://github.com/pixtolero/wt-leeks.git
cd wt-leeks
chmod +x install.sh
./install.sh
```

The installer supports apt, dnf, and pacman-based distributions. It installs the application in the current user's profile; system package installation may request your administrator password.

Launch **WT Leaks Tracker** from your desktop application menu.

### System-wide install (Makefile)

To install for all users into `/usr` (`/usr/bin/wt-leak-tracker`, `/usr/share/applications`, `/usr/share/icons/hicolor`):

```bash
sudo make install
```

`PREFIX` and `DESTDIR` are honored (`sudo make install PREFIX=/usr/local DESTDIR=...`). Remove it with `sudo make uninstall`.

### Packages (deb, rpm, arch) and Nix

Release builds for Debian, RPM, and Arch Linux are produced with [nfpm](https://nfpm.goreleaser.com/) from `packaging/nfpm.yaml` and published as assets on [GitHub Releases](https://github.com/pixtolero/wt-leeks/releases) for every `v*` tag. The same workflow builds and checks the Nix flake: on NixOS (or any system with Nix) install or run with:

```bash
nix run github:pixtolero/wt-leeks
```

To build packages by hand:

```bash
VERSION=$(git describe --tags --always) nfpm package -f packaging/nfpm.yaml -p deb -t dist/   # or -p rpm / -p arch
```

### Flatpak

A Flatpak manifest (`packaging/flatpak/io.github.pixtolero.WTLeaksTracker.yml`) builds the application on the GNOME 48 runtime, with `requests`, `beautifulsoup4` and `reportlab` bundled from PyPI (pinned sources in `python3-requirements.json`). Every release also publishes a single-file bundle `wt-leak-tracker.flatpak` as a release asset. To build and install it locally:

```bash
flatpak install --user --or-update org.gnome.Platform//48 org.gnome.Sdk//48
flatpak-builder --user --install --force-clean build packaging/flatpak/io.github.pixtolero.WTLeaksTracker.yml
flatpak run io.github.pixtolero.WTLeaksTracker
```

To run it manually:

```bash
python3 ~/.local/share/wt-leak-tracker/app/wt_leak_tracker.py
```

## Command-line options

```bash
python3 wt_leak_tracker.py --sync
python3 wt_leak_tracker.py --lang en
python3 wt_leak_tracker.py --feed-url "https://raw.githubusercontent.com/pixtolero/wt-leeks/main/leaks_feed.json"
```

Supported language codes: `en`, `fr`, `es`, `de`, `ru`, and `it`. The language can also be changed in Settings and is applied immediately.

## User data

The SQLite database, screenshots, and preferences are stored in:

```
~/.local/share/wt-leak-tracker/
```

Set `WT_LEAKS_TRACKER_HOME` to use a different data directory.

## Automatic in-game detection

In addition to the gszabi99 changelog, each sync checks the public [WT Vehicles API](https://wtvehiclesapi.duckdns.org/docs/). The first successful API sync stores a baseline; later syncs compare newly appearing vehicle identifiers against tracked leaks by normalized name, nation, and vehicle category. A unique candidate is shown in the vehicle detail page for manual confirmation or rejection; the app never changes a leak to “In game” from an API match without confirmation. The vehicle detail endpoint supplies the patch version when available.

The API catalogue is paginated and cached locally in the SQLite database. Ambiguous matches are ignored, and API outages do not interrupt the regular gszabi99 and community-feed syncs. Status history records the previous and new status for each transition.

## Community feed

Feed entries are community-sourced reports, not official Gaijin announcements. They may be incomplete, delayed, or inaccurate. Always check the source notes before treating a report as confirmed.

## Uninstall

Remove the launcher, icon, and installed application files:

```bash
rm -f ~/.local/share/applications/io.github.pixto.WTLeakTracker.desktop
rm -f ~/.local/share/icons/hicolor/scalable/apps/io.github.pixto.WTLeakTracker.svg
rm -rf ~/.local/share/wt-leak-tracker/app
```

User data is intentionally preserved. To remove it as well, delete `~/.local/share/wt-leak-tracker/`.

## License

MIT. See [LICENSE](LICENSE).
