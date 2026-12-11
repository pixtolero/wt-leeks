# WT Leaks Tracker

A GTK 4 / libadwaita desktop application for tracking War Thunder vehicles found in game files and community leak reports.

## Features

- Synchronize vehicle data with [gszabi99](https://gszabi99.github.io/).
- Community JSON feed enabled by default: [leaks_feed.json](https://raw.githubusercontent.com/pixtolero/wt-leeks/main/leaks_feed.json).
- Manually add leak reports and screenshots.
- Search and filter by category, status, and nation.
- Track history and detect when vehicles appear in the game.
- Export a dated snapshot of the current leak status as Markdown or PDF.
- Cross-check newly added vehicle identifiers against the [WT Vehicles API](https://wtvehiclesapi.duckdns.org/docs/) and record the patch version when available.
- Localized interface: English, French, Spanish, German, Russian, and Italian.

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

In addition to the gszabi99 changelog, each sync checks the public [WT Vehicles API](https://wtvehiclesapi.duckdns.org/docs/). The first successful API sync stores a baseline; later syncs compare vehicle identifiers and only auto-mark a tracked leak when a newly appearing identifier matches its normalized name, nation, and vehicle category unambiguously. The vehicle detail endpoint supplies the patch version when available.

The API catalogue is paginated and cached locally in the SQLite database. If the API is unavailable or a match is ambiguous, no API-based status change is made; the regular gszabi99 and community-feed syncs continue normally.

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
