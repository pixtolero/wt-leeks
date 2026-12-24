"""GTK 4 / libadwaita interface package."""
from __future__ import annotations

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk

    HAVE_GTK = True
except (ImportError, ValueError):
    HAVE_GTK = False

    class _Stub:  # permet de définir les classes UI sans GTK (jamais exécutées)
        def __getattr__(self, name):
            return _Stub

    Adw = Gdk = GdkPixbuf = Gio = GLib = Gtk = _Stub()

from .app import App

__all__ = ["HAVE_GTK", "App"]
