"""GTK application entry point."""
from __future__ import annotations

from . import Adw, Gio

from ..config import APP_ID
from .window import LeakWindow


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.main_win = None

    def do_activate(self):
        if self.main_win is None:
            self.main_win = LeakWindow(self)
        self.main_win.present()

    def rebuild(self):
        """Rebuild the main window (language change)."""
        old = self.main_win
        self.main_win = LeakWindow(self, auto_sync=False)
        self.main_win.present()
        if old is not None:
            old.destroy()
