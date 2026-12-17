# WT Leaks Tracker

A GTK 4 / libadwaita desktop application for tracking War Thunder vehicles found in game files and community leak reports.

## Features

- Synchronize vehicle data with [gszabi99](https://gszabi99.github.io/).
- Community JSON feed enabled by default: [leaks_feed.json](https://raw.githubusercontent.com/pixtolero/wt-leeks/main/leaks_feed.json).
- Import leak reports and screenshots from a JSON file.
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

Ready-made packages are published as assets on [GitHub Releases](https://github.com/pixtolero/wt-leeks/releases) for every `v*` tag.

| Distribution | Recommended method |
| --- | --- |
| Debian, Ubuntu, Mint, Pop!\_OS | `.deb` package |
| Fedora, RHEL, openSUSE | `.rpm` package |
| Arch, Manjaro, EndeavourOS | Arch package |
| NixOS | Nix flake |
| Any distribution with Flatpak | Flatpak bundle |
| Others / full control | From source (`install.sh` or `make`) |

### Debian, Ubuntu, and derivatives

Download `wt-leak-tracker_<version>_all.deb` from the [latest release](https://github.com/pixtolero/wt-leeks/releases/latest) and install it:

```bash
sudo apt install ./wt-leak-tracker_0.1.4_all.deb
```

Updates are not automatic: download and reinstall the new `.deb` for each release.

### Fedora, RHEL, and openSUSE

Download `wt-leak-tracker-<version>-1.noarch.rpm` from the [latest release](https://github.com/pixtolero/wt-leeks/releases/latest):

```bash
sudo dnf install ./wt-leak-tracker-0.1.4-1.noarch.rpm    # Fedora, RHEL
sudo zypper install ./wt-leak-tracker-0.1.4-1.noarch.rpm # openSUSE
```

### Arch Linux and derivatives

Download `wt-leak-tracker-<version>-1-any.pkg.tar.zst` from the [latest release](https://github.com/pixtolero/wt-leeks/releases/latest):

```bash
sudo pacman -U wt-leak-tracker-0.1.4-1-any.pkg.tar.zst
```

### NixOS (and any system with Nix)

Run or install directly from the flake:

```bash
nix run github:pixtolero/wt-leeks
```

### Flatpak (any distribution)

Every release publishes a single-file bundle `wt-leak-tracker.flatpak`. Install it with:

```bash
flatpak install --user ./wt-leak-tracker.flatpak
flatpak run io.github.pixtolero.WTLeaksTracker
```

To build the bundle from the manifest instead (`packaging/flatpak/io.github.pixtolero.WTLeaksTracker.yml`, GNOME 48 runtime, with `requests`, `beautifulsoup4`, and `reportlab` bundled from pinned PyPI sources in `python3-requirements.json`):

```bash
flatpak install --user --or-update org.gnome.Platform//48 org.gnome.Sdk//48
flatpak-builder --user --install --force-clean build packaging/flatpak/io.github.pixtolero.WTLeaksTracker.yml
```

### From source (any distribution)

The installer detects apt, dnf, and pacman and installs the system dependencies (Python 3, PyGObject, GTK 4, libadwaita, `requests`, `beautifulsoup4`, `reportlab`), then installs the application in the current user's profile (`~/.local/share/wt-leak-tracker/`):

```bash
git clone https://github.com/pixtolero/wt-leeks.git
cd wt-leeks
chmod +x install.sh
./install.sh
```

Launch **WT Leaks Tracker** from your desktop application menu.

To install for all users into `/usr` instead (`/usr/bin/wt-leak-tracker`, `/usr/share/applications`, `/usr/share/icons/hicolor`):

```bash
sudo make install
```

`PREFIX` and `DESTDIR` are honored (`sudo make install PREFIX=/usr/local DESTDIR=...`). Remove it with `sudo make uninstall`.

To build packages by hand (requires [nfpm](https://nfpm.goreleaser.com/)):

```bash
VERSION=$(git describe --tags --always) nfpm package -f packaging/nfpm.yaml -p deb -t dist/   # or -p rpm / -p arch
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
python3 wt_leak_tracker.py --list --json
python3 wt_leak_tracker.py --export md --out report.md
```

`--list` prints every tracked leak (add `--json` for machine-readable output, handy for scripts and bots). `--export md|pdf` writes the same dated leak report as the Settings window, `--out FILE` choosing the destination (default: `wt-leaks-report-<date>.<ext>`).

Supported language codes: `en`, `fr`, `es`, `de`, `ru`, and `it`. The language can also be changed in Settings and is applied immediately.

## Background sync (systemd)

To keep the tracker fresh without opening the app, install the provided user units (`packaging/systemd/`), which run `wt-leak-tracker --sync` every day:

```bash
mkdir -p ~/.config/systemd/user
cp packaging/systemd/wt-leak-sync.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now wt-leak-sync.timer
systemctl --user list-timers wt-leak-sync.timer    # check the next run
```

`Persistent=true` catches up after the machine was off. Desktop notifications from the GUI only fire while the app runs; the timer just keeps the database current.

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
rm -f ~/.local/share/applications/io.github.pixtolero.WTLeaksTracker.desktop
rm -f ~/.local/share/icons/hicolor/scalable/apps/io.github.pixtolero.WTLeaksTracker.svg
rm -rf ~/.local/share/wt-leak-tracker/app
```

User data is intentionally preserved. To remove it as well, delete `~/.local/share/wt-leak-tracker/`.

## Development

The implementation lives in the `wt_leaks_tracker/` package; `wt_leak_tracker.py` at the repository root is a thin launcher that keeps `python3 wt_leak_tracker.py …` and `import wt_leak_tracker` working. Interface translations are JSON files under `wt_leaks_tracker/locales/` — editing one requires no Python knowledge.

Common checks (run from the repository root):

```bash
make check        # byte-compile every module
make lint         # ruff (config in pyproject.toml)
make typecheck    # mypy
make test         # unit tests (unittest discover)
make coverage     # pytest + coverage report (needs pytest-cov)
```

Dev tools are `pip install -e .[dev]` (or `pip install ruff mypy pytest pytest-cov`) — CI installs them in a venv. The HTTP layer (`wt_leaks_tracker/http.py`) shares one session with retry/backoff for every remote call, and caches the gszabi99 page and community feed with `ETag`/`If-None-Match` under `~/.local/share/wt-leak-tracker/cache/`. The application version is defined once in `wt_leaks_tracker/config.py` and reused by the User-Agent, the Settings window, and `pyproject.toml`.

## License

MIT. See [LICENSE](LICENSE).
