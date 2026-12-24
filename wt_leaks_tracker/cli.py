"""Command-line entry point (GUI when run without arguments)."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import requests

from .i18n import LANGS, category_display, nation_display, set_lang, status_label, tr
from .report import export_status_csv, export_status_markdown, export_status_pdf, export_status_xml
from .store import Store
from .sync import SyncError, format_counts, run_sync
from .ui import HAVE_GTK, App


def _print_leaks(store: Store, as_json: bool) -> None:
    rows = store.vehicles()
    rows.sort(key=lambda v: (v["category"], v["nation"], v["name"].casefold()))
    if as_json:
        print(json.dumps([dict(v) for v in rows], ensure_ascii=False, indent=1))
        return
    for v in rows:
        status = status_label(v["status"])
        version = f" · v{v['release_version']}" if v["release_version"] else ""
        print(f"{v['name']} — {nation_display(v['nation'])} · {category_display(v['category'])}"
              f" · {status}{version}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="WT Leaks Tracker")
    ap.add_argument("--sync", action="store_true", help="sync without the GUI")
    ap.add_argument("--html", metavar="FILE", help="with --sync: parse a local HTML file")
    ap.add_argument("--import", dest="import_file", metavar="FILE", help="import a leaks JSON file and exit")
    ap.add_argument("--no-images", action="store_true", help="with --sync: do not download images")
    ap.add_argument("--publish", metavar="DIR", help="export the community feed (leaks_feed.json + images/) to DIR")
    ap.add_argument("--feed-url", metavar="URL", help="set the community feed URL (empty to disable) and exit")
    ap.add_argument("--lang", choices=list(LANGS), help="set the interface language and exit")
    ap.add_argument("--list", action="store_true", help="print tracked leaks and exit")
    ap.add_argument("--json", dest="as_json", action="store_true", help="with --list: output machine-readable JSON")
    ap.add_argument("--export", choices=("md", "pdf", "csv", "xml"), metavar="FORMAT",
                    help="export a leak report (md, pdf, csv, or xml) and exit")
    ap.add_argument("--out", metavar="FILE", help="with --export: destination file (default: wt-leaks-report-<date>.<ext>)")
    args = ap.parse_args(argv)
    store = Store()
    set_lang(store.get_setting("language", "en"))
    if args.lang:
        store.set_setting("language", args.lang)
        print(f"Language: {LANGS[args.lang]}")
        return 0
    if args.feed_url is not None:
        store.set_setting("feed_url", args.feed_url.strip())
        print(f"Feed URL: {args.feed_url.strip() or '(disabled)'}")
        return 0
    if args.publish:
        print(tr("t.exported", n=store.export_feed(Path(args.publish)), path=args.publish))
        return 0
    if args.list:
        _print_leaks(store, args.as_json)
        return 0
    if args.export:
        dest = Path(args.out) if args.out else Path(f"wt-leaks-report-{date.today().isoformat()}.{args.export}")
        exporters = {
            "md": export_status_markdown,
            "pdf": export_status_pdf,
            "csv": export_status_csv,
            "xml": export_status_xml,
        }
        count = exporters[args.export](store, dest)
        print(tr("t.report_exported", n=count, path=str(dest)))
        return 0
    if args.import_file:
        try:
            added, skipped = store.import_leaks(Path(args.import_file))
        except Exception as e:
            print(tr("import.fail", err=e), file=sys.stderr)
            return 1
        print(tr("import.done", added=added, skipped=skipped))
        return 0
    if args.sync:
        html = Path(args.html).read_text(encoding="utf-8") if args.html else None
        try:
            print(tr("sync.ok", counts=format_counts(run_sync(html, download=not args.no_images))))
        except (SyncError, requests.RequestException) as e:
            print(tr("sync.fail", err=e), file=sys.stderr)
            return 1
        return 0
    if not HAVE_GTK:
        print("GTK4 / libadwaita / python-gobject not found.\n"
              "Install: sudo pacman -S gtk4 libadwaita python-gobject", file=sys.stderr)
        return 1
    return App().run(sys.argv[:1])

