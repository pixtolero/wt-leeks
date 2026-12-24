"""Settings window."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from . import Adw, GLib, Gtk

from .. import __version__
from ..config import DATA_DIR, DEFAULT_ARCHIVE_DAYS, DEFAULT_FEED_URL
from ..i18n import LANG, LANGS, set_lang, tr
from ..report import export_status_markdown, export_status_pdf
from ..store import Store
from .common import _escape_closes


class SettingsWindow(Adw.Window):
    ARCHIVE_CHOICES = [0, 7, 30, 90]

    def __init__(self, parent, store: Store, on_language):
        super().__init__(transient_for=parent, modal=True)
        self.store, self.on_language, self.parent_win = store, on_language, parent
        self.set_title(tr("set.title"))
        self.set_default_size(480, 640)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        page = Adw.PreferencesPage()

        grp = Adw.PreferencesGroup(title=tr("set.general"))
        self.codes = list(LANGS)
        self.lang_row = Adw.ComboRow(title=tr("set.language"), subtitle=tr("set.language_desc"))
        self.lang_row.set_model(Gtk.StringList.new([LANGS[c] for c in self.codes]))
        self.lang_row.set_selected(self.codes.index(LANG) if LANG in self.codes else 0)
        self.lang_row.connect("notify::selected", self._changed)
        grp.add(self.lang_row)
        self.arch_row = Adw.ComboRow(title=tr("set.archive"), subtitle=tr("set.archive_desc"))
        self.arch_row.set_model(Gtk.StringList.new(
            [tr("set.never") if d == 0 else tr("set.days", n=d) for d in self.ARCHIVE_CHOICES]))
        cur = int(self.store.get_setting("archive_days", str(DEFAULT_ARCHIVE_DAYS)) or 0)
        self.arch_row.set_selected(self.ARCHIVE_CHOICES.index(cur) if cur in self.ARCHIVE_CHOICES else 2)
        self.arch_row.connect("notify::selected", lambda r, _p: self.store.set_setting(
            "archive_days", str(self.ARCHIVE_CHOICES[r.get_selected()])))
        grp.add(self.arch_row)
        data = Adw.ActionRow(title=tr("set.data"), subtitle=GLib.markup_escape_text(str(DATA_DIR)))
        data.set_subtitle_selectable(True)
        grp.add(data)
        page.add(grp)

        feed = Adw.PreferencesGroup(title=tr("set.feed_group"), description=tr("set.feed_desc"))
        self.feed_row = Adw.EntryRow(title=tr("set.feed_url"))
        self.feed_row.set_show_apply_button(True)
        self.feed_row.set_text(self.store.get_setting("feed_url", DEFAULT_FEED_URL))
        self.feed_row.connect("apply", lambda r: self.store.set_setting("feed_url", r.get_text().strip()))
        feed.add(self.feed_row)
        page.add(feed)

        maint = Adw.PreferencesGroup(title=tr("set.maint"))
        version_row = Adw.ActionRow(title=tr("set.version"), subtitle=__version__)
        maint.add(version_row)
        exp = Adw.ActionRow(title=tr("set.export"), subtitle=tr("set.export_desc"))
        btn = Gtk.Button(label=tr("set.export"), valign=Gtk.Align.CENTER)
        btn.connect("clicked", self._export)
        exp.add_suffix(btn)
        maint.add(exp)
        for key, fmt in (("set.report_md", "md"), ("set.report_pdf", "pdf")):
            row = Adw.ActionRow(title=tr(key))
            button = Gtk.Button(label=tr(key), valign=Gtk.Align.CENTER)
            button.connect("clicked", self._export_report, fmt)
            row.add_suffix(button)
            maint.add(row)
        page.add(maint)

        tv.set_content(page)
        self.set_content(tv)
        _escape_closes(self)

    def _export(self, *_):
        dlg = Gtk.FileDialog()
        dlg.set_title(tr("set.export"))

        def done(d, res):
            try:
                folder = d.select_folder_finish(res)
            except GLib.Error:
                return
            try:
                n = self.store.export_feed(Path(folder.get_path()))
                self.parent_win.toast(tr("t.exported", n=n, path=folder.get_path()))
            except Exception as e:
                self.parent_win.toast(tr("t.export_fail", err=str(e) or e.__class__.__name__))

        dlg.select_folder(self, None, done)

    def _export_report(self, _button, fmt):
        dlg = Gtk.FileDialog()
        ext = ".md" if fmt == "md" else ".pdf"
        dlg.set_title(tr("set.report_md" if fmt == "md" else "set.report_pdf"))
        dlg.set_initial_name(f"wt-leaks-report-{date.today().isoformat()}{ext}")

        def done(d, res):
            try:
                target = d.save_finish(res)
            except GLib.Error:
                return
            try:
                path = Path(target.get_path())
                count = (export_status_markdown(self.store, path) if fmt == "md"
                         else export_status_pdf(self.store, path))
                self.parent_win.toast(tr("t.report_exported", n=count, path=str(path)))
            except Exception as e:
                self.parent_win.toast(tr("t.report_export_fail", err=str(e) or e.__class__.__name__))

        dlg.save(self, None, done)

    def _changed(self, row, _pspec):
        code = self.codes[row.get_selected()]
        if code == LANG:
            return
        self.store.set_setting("language", code)
        set_lang(code)
        self.close()
        self.on_language()
