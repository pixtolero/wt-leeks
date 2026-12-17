#!/usr/bin/env bash
set -euo pipefail
APP_ID="io.github.pixtolero.WTLeaksTracker"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_DIR="$DATA_HOME/wt-leak-tracker/app"
APPLICATIONS_DIR="$DATA_HOME/applications"
ICON_DIR="$DATA_HOME/icons/hicolor/scalable/apps"
PYTHON="${PYTHON:-python3}"

if [[ ! -f "$SCRIPT_DIR/wt_leak_tracker.py" || ! -d "$SCRIPT_DIR/wt_leaks_tracker" ]]; then
  echo "Error: run install.sh from the directory containing wt_leak_tracker.py and wt_leaks_tracker/." >&2
  exit 1
fi

if ! "$PYTHON" -c 'import requests, bs4, reportlab, gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")' >/dev/null 2>&1; then
  echo "Installing system dependencies…"
  if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update
    sudo apt-get install -y python3 python3-gi python3-requests python3-bs4 python3-reportlab gir1.2-gtk-4.0 gir1.2-adw-1
  elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y python3 python3-gobject python3-requests python3-beautifulsoup4 python3-reportlab gtk4 libadwaita
  elif command -v pacman >/dev/null 2>&1; then
    sudo pacman -Sy --needed --noconfirm python gtk4 libadwaita python-gobject python-requests python-beautifulsoup4 python-reportlab
  else
    echo "Please install Python 3, PyGObject, GTK 4, libadwaita, requests, beautifulsoup4, and reportlab manually." >&2
    exit 1
  fi
fi

"$PYTHON" -c 'import requests, bs4, reportlab, gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")' || { echo "Dependencies are unavailable for $PYTHON." >&2; exit 1; }
mkdir -p "$APP_DIR" "$APPLICATIONS_DIR" "$ICON_DIR"
rm -rf "$APP_DIR/wt_leaks_tracker"
cp -R "$SCRIPT_DIR/wt_leaks_tracker" "$APP_DIR/wt_leaks_tracker"
find "$APP_DIR/wt_leaks_tracker" -type d -name __pycache__ -prune -exec rm -rf {} +
install -m 755 "$SCRIPT_DIR/wt_leak_tracker.py" "$APP_DIR/wt_leak_tracker.py"
install -m 644 "$SCRIPT_DIR/icons/io.github.pixtolero.WTLeaksTracker.svg" "$ICON_DIR/$APP_ID.svg"
cat > "$APPLICATIONS_DIR/$APP_ID.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=WT Leaks Tracker
Comment=Suivi des leaks et véhicules War Thunder
Exec=$PYTHON $APP_DIR/wt_leak_tracker.py
Icon=$APP_ID
Terminal=false
Categories=Game;Utility;
StartupNotify=true
EOF
chmod 644 "$APPLICATIONS_DIR/$APP_ID.desktop"
# remove the launcher and icon installed under the previous application id
rm -f "$APPLICATIONS_DIR/io.github.pixto.WTLeakTracker.desktop" "$ICON_DIR/io.github.pixto.WTLeakTracker.svg"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true
echo "Installation complete. Launch WT Leaks Tracker from your applications menu."
