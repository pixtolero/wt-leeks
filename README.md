# WT Leaks Tracker

A GTK 4 / libadwaita desktop application for tracking War Thunder vehicles found in game files and community leak reports.

## Features

- Synchronize vehicle data with [gszabi99](https://gszabi99.github.io/).
- Community JSON feed enabled by default: [leaks_feed.json](https://raw.githubusercontent.com/pixtolero/wt-leeks/main/leaks_feed.json).
- Manually add leak reports and screenshots.
- Search and filter by category, status, and nation.
- Track history and detect when vehicles appear in the game.
- Localized interface: English, French, Spanish, German, Russian, and Italian.

## Requirements

Linux, Python 3.10+, GTK 4, libadwaita, and PyGObject.
Python dependencies: `requests` and `beautifulsoup4`.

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
