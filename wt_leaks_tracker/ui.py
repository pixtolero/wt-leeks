"""GTK 4 / libadwaita interface."""
from __future__ import annotations

import threading
from datetime import date, datetime
from pathlib import Path

try:  # la couche GTK est optionnelle pour le mode --sync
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

from . import __version__
from .config import (
    APP_ID,
    CATEGORIES,
    DATA_DIR,
    DEFAULT_ARCHIVE_DAYS,
    DEFAULT_FEED_URL,
    NATIONS,
    STATUS_CLASS,
    UNKNOWN_NATION,
)
from .i18n import LANG, LANGS, category_display, event_text, nation_display, set_lang, status_label, tr
from .images import cache_vehicle_image
from .matching import _plain
from .report import export_status_markdown, export_status_pdf
from .store import Store, category_key, nation_key
from .sync import format_counts, run_sync
from .wtapi import WT_API_COUNTRIES
from .util import now

CSS = """
.group-header { color: @accent_color; font-weight: bold; padding: 14px 12px 4px 12px; }
.badge { border-radius: 99px; padding: 1px 10px; font-size: smaller; font-weight: bold; }
.badge-unused  { background: alpha(@warning_bg_color, 0.25); color: @warning_color; }
.badge-leaked  { background: alpha(@accent_bg_color, 0.22); color: @accent_color; }
.badge-ingame  { background: alpha(@success_bg_color, 0.25); color: @success_color; }
.badge-removed { background: alpha(@error_bg_color, 0.25);   color: @error_color; }
.badge-source  { background: alpha(@window_fg_color, 0.10); }
.badge-new     { background: @accent_bg_color; color: @accent_fg_color; }
dropdown.filter-active > button { box-shadow: inset 0 0 0 2px @accent_color; }
.thumb-tile { min-width: 180px; min-height: 112px; }
.detail-hero { padding: 18px; border-radius: 14px; background: alpha(@accent_bg_color, 0.10); }
.detail-card { padding: 16px; border-radius: 12px; background: alpha(@window_fg_color, 0.045); }
.detail-section-title { font-weight: 700; font-size: 1.05em; }
.detail-value { font-weight: 600; }
.detail-meta-label { color: alpha(@window_fg_color, 0.68); font-size: 0.9em; }
.detail-timeline { padding: 8px 0; border-bottom: 1px solid alpha(@window_fg_color, 0.10); }
"""


def _label(text="", xalign=0.0, css=None, wrap=False, ellipsize=False):
    lab = Gtk.Label(label=text, xalign=xalign)
    if css:
        for c in ([css] if isinstance(css, str) else css):
            lab.add_css_class(c)
    if wrap:
        lab.set_wrap(True)
    if ellipsize:
        lab.set_ellipsize(3)  # Pango.EllipsizeMode.END
    return lab


def _badge(text, css):
    b = _label(text, 0.5, ["badge", css])
    b.set_valign(Gtk.Align.CENTER)
    return b


def _margins(widget, v=0, h=None):
    h = v if h is None else h
    widget.set_margin_top(v)
    widget.set_margin_bottom(v)
    widget.set_margin_start(h)
    widget.set_margin_end(h)


def _image_filters():
    flt = Gtk.FileFilter()
    flt.set_name(tr("images"))
    flt.add_mime_type("image/*")
    store = Gio.ListStore.new(Gtk.FileFilter)
    store.append(flt)
    return store


def confirm(parent, heading, body, ok_label, on_ok, destructive=False, extra=None):
    """Confirmation dialog (AdwAlertDialog if available, else AdwMessageDialog)."""
    appearance = Adw.ResponseAppearance.DESTRUCTIVE if destructive else Adw.ResponseAppearance.SUGGESTED
    if hasattr(Adw, "AlertDialog"):
        dlg = Adw.AlertDialog.new(heading, body)
        dlg.add_response("cancel", tr("btn.cancel"))
        dlg.add_response("ok", ok_label)
        dlg.set_response_appearance("ok", appearance)
        dlg.set_close_response("cancel")
        if extra is not None:
            dlg.set_extra_child(extra)

        def done(d, res):
            if d.choose_finish(res) == "ok":
                on_ok()

        dlg.choose(parent, None, done)
    else:
        dlg = Adw.MessageDialog.new(parent, heading, body)
        dlg.add_response("cancel", tr("btn.cancel"))
        dlg.add_response("ok", ok_label)
        dlg.set_response_appearance("ok", appearance)
        dlg.set_close_response("cancel")
        if extra is not None:
            dlg.set_extra_child(extra)
        dlg.connect("response", lambda d, r: on_ok() if r == "ok" else None)
        dlg.present()


def _escape_closes(win):
    ctl = Gtk.ShortcutController()
    ctl.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("Escape"),
                                      Gtk.CallbackAction.new(lambda *a: win.close() or True)))
    win.add_controller(ctl)


class LeakRow(Gtk.ListBoxRow):
    def __init__(self, v: dict, is_new: bool = False, has_api_review: bool = False):
        super().__init__()
        self.v = v
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        _margins(box, 8, 12)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        left.set_hexpand(True)
        left.append(_label(v["name"], ellipsize=True))
        left.append(_label(self.subtitle(v), css=["dim-label", "caption"], ellipsize=True))
        box.append(left)
        if is_new:
            box.append(_badge(tr("badge.new"), "badge-new"))
        if has_api_review:
            box.append(_badge(tr("api.pending_badge"), "badge-leaked"))
        box.append(_badge(status_label(v["status"]), STATUS_CLASS[v["status"]]))
        self.set_child(box)

    @staticmethod
    def subtitle(v):
        if v["status"] == "added_to_game":
            bits = [tr("sub.in_game", date=v["status_changed_at"][:10])]
            if v["release_version"]:
                bits.append(f"v{v['release_version']}")
        else:
            bits = [tr("sub.tracked", date=v["tracked_at"][:10]) if v["source"] == "manual"
                    else tr("sub.seen", date=v["first_seen_date"] or v["tracked_at"][:10])]
            if v["first_seen_version"]:
                bits.append(f"v{v['first_seen_version']}")
        if v["source"] == "manual":
            bits.append(tr("sub.manual"))
        elif v["origin"] == "leaked":
            bits.append(tr("sub.leaked"))
        return " · ".join(bits)


class VehicleEditor(Adw.Window):
    """Add / edit a leak (name, nation, category, note, screenshots)."""

    def __init__(self, parent, store: Store, vehicle: dict | None, on_saved):
        super().__init__(transient_for=parent, modal=True)
        self.store, self.vehicle, self.on_saved, self.parent_win = store, vehicle, on_saved, parent
        self.pending: list[Path] = []
        self.set_title(tr("editor.edit") if vehicle else tr("editor.add"))
        self.set_default_size(520, 640)

        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        hb.set_show_start_title_buttons(False)
        hb.set_show_end_title_buttons(False)
        cancel = Gtk.Button(label=tr("btn.cancel"))
        cancel.connect("clicked", lambda *_: self.close())
        save = Gtk.Button(label=tr("btn.save"))
        save.add_css_class("suggested-action")
        save.connect("clicked", self.on_save)
        hb.pack_start(cancel)
        hb.pack_end(save)
        tv.add_top_bar(hb)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        _margins(page, 18)

        grp = Adw.PreferencesGroup()
        self.name_row = Adw.EntryRow(title=tr("f.name"))
        grp.add(self.name_row)
        self.nations = NATIONS + [UNKNOWN_NATION]
        self.nation_row = Adw.ComboRow(title=tr("f.nation"))
        self.nation_row.set_model(Gtk.StringList.new([nation_display(n) for n in self.nations]))
        grp.add(self.nation_row)
        self.cat_row = Adw.ComboRow(title=tr("f.category"))
        self.cat_row.set_model(Gtk.StringList.new([category_display(c) for c in CATEGORIES]))
        grp.add(self.cat_row)
        self.note_row = Adw.EntryRow(title=tr("f.note"))
        grp.add(self.note_row)
        page.append(grp)

        shots = Adw.PreferencesGroup(title=tr("d.screens"))
        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_files = Gtk.Button(label=tr("f.choose"))
        b_files.connect("clicked", self.choose_files)
        b_paste = Gtk.Button(label=tr("f.paste"))
        b_paste.connect("clicked", self.paste_clipboard)
        btns.append(b_files)
        btns.append(b_paste)
        shots.add(btns)
        self.flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3,
                                column_spacing=8, row_spacing=8)
        shots.add(self.flow)
        if vehicle:
            shots.set_description(tr("f.shots_desc"))
        page.append(shots)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(page)
        tv.set_content(scroll)
        self.set_content(tv)

        if vehicle:
            self.name_row.set_text(vehicle["name"])
            self.note_row.set_text(vehicle["note"])
            n = vehicle["nation"] if vehicle["nation"] in self.nations else UNKNOWN_NATION
            self.nation_row.set_selected(self.nations.index(n))
            if vehicle["category"] in CATEGORIES:
                self.cat_row.set_selected(CATEGORIES.index(vehicle["category"]))
        else:
            self.nation_row.set_selected(len(self.nations) - 1)
        _escape_closes(self)

    def refresh_pending(self):
        child = self.flow.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.flow.remove(child)
            child = nxt
        for p in self.pending:
            pic = Gtk.Picture.new_for_filename(str(p))
            pic.set_size_request(140, 90)
            pic.set_can_shrink(True)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            self.flow.append(pic)

    def choose_files(self, *_):
        dlg = Gtk.FileDialog()
        dlg.set_title(tr("d.screens"))
        dlg.set_filters(_image_filters())

        def done(d, res):
            try:
                files = d.open_multiple_finish(res)
            except GLib.Error:
                return
            for i in range(files.get_n_items()):
                path = files.get_item(i).get_path()
                if path:
                    self.pending.append(Path(path))
            self.refresh_pending()

        dlg.open_multiple(self, None, done)

    def paste_clipboard(self, *_):
        clip = self.get_clipboard()

        def done(c, res):
            try:
                tex = c.read_texture_finish(res)
            except GLib.Error:
                tex = None
            if tex is None:
                self.parent_win.toast(tr("t.no_clip"))
                return
            tmp = DATA_DIR / "tmp"
            tmp.mkdir(parents=True, exist_ok=True)
            path = tmp / f"capture_{datetime.now():%Y%m%d_%H%M%S}.png"
            tex.save_to_png(str(path))
            self.pending.append(path)
            self.refresh_pending()

        clip.read_texture_async(None, done)

    def on_save(self, *_):
        name = self.name_row.get_text().strip()
        if not name:
            self.parent_win.toast(tr("t.name_required"))
            return
        nation = self.nations[self.nation_row.get_selected()]
        cat = CATEGORIES[self.cat_row.get_selected()]
        note = self.note_row.get_text().strip()
        if self.vehicle:
            self.store.update(self.vehicle["id"], name, nation, cat, note)
            self.store.add_images(self.vehicle["id"], self.pending)
            vid = self.vehicle["id"]
        else:
            vid = self.store.add_manual(name, nation, cat, note, self.pending)
        self.close()
        self.on_saved(vid)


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


class LeakWindow(Adw.ApplicationWindow):
    def __init__(self, app, auto_sync: bool = True):
        super().__init__(application=app)
        self.app = app
        self.store = Store()
        self.syncing = False
        self.selected_id: int | None = None
        # filter state: raw values (None = all)
        self.f_group = self.f_cat = self.f_nation = None
        self.f_status = "active"          # in-game / removed leaks are hidden by default
        self.prev_seen = self.store.get_setting("last_seen", "")   # for the "New" badges
        self.store.set_setting("last_seen", now())
        self.vals_group = [None, "unused_assets", "community"]
        self.vals_cat = [None] + CATEGORIES
        self.vals_status = ["active", "api_review", None] + list(STATUS_CLASS)
        self.vals_nation = [None]
        self._updating_filters = False
        self._fetching: set[int] = set()
        self._failed: set[int] = set()
        self.pending_review_ids: set[int] = set()
        self.set_title(tr("app.title"))
        self.set_default_size(1240, 800)
        self._load_css()

        self.overlay = Adw.ToastOverlay()
        tv = Adw.ToolbarView()

        # title bar: import | search | sync, settings
        hb = Adw.HeaderBar()
        self.search = Gtk.SearchEntry(placeholder_text=tr("search.ph"), hexpand=True)
        self.search.set_size_request(360, -1)
        self.search.connect("search-changed", lambda *_: self.refilter())
        hb.set_title_widget(self.search)
        imp = Gtk.Button(icon_name="document-open-symbolic", tooltip_text=tr("tip.import"))
        imp.connect("clicked", lambda *_: self.import_file())
        hb.pack_start(imp)
        settings = Gtk.Button(icon_name="preferences-system-symbolic", tooltip_text=tr("tip.settings"))
        settings.connect("clicked", lambda *_: SettingsWindow(self, self.store, self.app.rebuild).present())
        hb.pack_end(settings)
        self.sync_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=tr("tip.sync"))
        self.sync_btn.connect("clicked", lambda *_: self.start_sync())
        self.spinner = Gtk.Spinner(visible=False)
        hb.pack_end(self.sync_btn)
        hb.pack_end(self.spinner)
        tv.add_top_bar(hb)

        # filter bar
        fb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        _margins(fb, 6, 12)
        self.dd_group = self._dropdown(
            fb, [tr("all.groups"), tr("group.unused_assets"), tr("group.community_leaks")], "f_group", "vals_group")
        self.dd_cat = self._dropdown(
            fb, [tr("all.cats")] + [category_display(c) for c in CATEGORIES], "f_cat", "vals_cat")
        self.dd_status = self._dropdown(
            fb, [tr("status.active"), tr("api.queue"), tr("all.status")] + [status_label(s) for s in STATUS_CLASS], "f_status", "vals_status")
        self._updating_filters = True
        self.dd_status.set_selected(0)    # "Active": unused + leaked
        self.dd_status.add_css_class("filter-active")
        self._updating_filters = False
        self.dd_nation = self._dropdown(fb, [tr("all.nations")], "f_nation", "vals_nation")
        self.count_lbl = _label("", 1.0, "dim-label")
        self.count_lbl.set_hexpand(True)
        fb.append(self.count_lbl)
        tv.add_top_bar(fb)

        # list (left) + detail (right)
        self.listbox = Gtk.ListBox()
        self.listbox.add_css_class("navigation-sidebar")
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.set_filter_func(self._filter)
        self.listbox.set_sort_func(self._sort)
        self.listbox.set_header_func(self._header)
        self.listbox.set_placeholder(_label(tr("no_results"), 0.5, "dim-label"))
        self.listbox.connect("row-selected", self.on_row_selected)
        left = Gtk.ScrolledWindow()
        left.set_child(self.listbox)

        self.detail_stack = Gtk.Stack()
        empty = Adw.StatusPage(icon_name="find-location-symbolic", title=tr("empty.title"),
                               description=tr("empty.desc"))
        self.detail_stack.add_named(empty, "empty")
        self.detail_scroll = Gtk.ScrolledWindow()
        self.detail_stack.add_named(self.detail_scroll, "detail")

        split = Adw.OverlaySplitView()
        split.set_sidebar(left)
        split.set_content(self.detail_stack)
        split.set_show_sidebar(True)
        split.set_min_sidebar_width(380)
        split.set_max_sidebar_width(560)
        split.set_sidebar_width_fraction(0.38)
        tv.set_content(split)

        self.overlay.set_child(tv)
        self.set_content(self.overlay)

        self.reload()
        if auto_sync:
            GLib.timeout_add(400, self._auto_sync)   # automatic sync at startup

    # -- UI helpers --
    def _load_css(self):
        prov = Gtk.CssProvider()
        try:
            prov.load_from_string(CSS)
        except AttributeError:
            prov.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def _dropdown(self, box, items, attr, vals_attr):
        dd = Gtk.DropDown.new_from_strings(items)
        dd.connect("notify::selected", self._on_filter_changed, attr, vals_attr)
        box.append(dd)
        return dd

    def toast(self, text: str):
        self.overlay.add_toast(Adw.Toast.new(text))

    def _auto_sync(self):
        self.start_sync()
        return False

    # -- filters / sort / headers --
    def _on_filter_changed(self, dd, _pspec, attr, vals_attr):
        if self._updating_filters:
            return
        setattr(self, attr, getattr(self, vals_attr)[dd.get_selected()])
        dd.remove_css_class("filter-active")
        if getattr(self, attr) is not None:
            dd.add_css_class("filter-active")
        self.refilter()

    def _filter(self, row) -> bool:
        v = row.v
        if self.f_group == "unused_assets" and not (v["source"] == "gszabi99" and v["origin"] == "unused"):
            return False
        if self.f_group == "community" and v["source"] != "community":
            return False
        if self.f_cat is not None and v["category"] != self.f_cat:
            return False
        if self.f_status == "active":
            if v["status"] not in ("unused", "leaked"):
                return False
        elif self.f_status == "api_review":
            if v["id"] not in self.pending_review_ids:
                return False
        elif self.f_status is not None and v["status"] != self.f_status:
            return False
        if self.f_nation is not None and v["nation"] != self.f_nation:
            return False
        q = _plain(self.search.get_text())
        if q and q not in _plain(f"{v['name']} {v['nation']} {nation_display(v['nation'])} {v['note']}"):
            return False
        return True

    def _sort(self, a, b) -> int:
        ka = (category_key(a.v["category"]), nation_key(a.v["nation"]), a.v["name_norm"])
        kb = (category_key(b.v["category"]), nation_key(b.v["nation"]), b.v["name_norm"])
        return (ka > kb) - (ka < kb)

    def _header(self, row, before):
        key = (row.v["category"], row.v["nation"])
        if before is None or (before.v["category"], before.v["nation"]) != key:
            row.set_header(_label(f"{category_display(row.v['category'])} · {nation_display(row.v['nation'])}",
                                  css="group-header"))
        else:
            row.set_header(None)

    def refilter(self):
        self.listbox.invalidate_filter()
        self.listbox.invalidate_headers()
        n = 0
        child = self.listbox.get_first_child()
        while child is not None:
            if isinstance(child, LeakRow) and self._filter(child):
                n += 1
            child = child.get_next_sibling()
        label = tr("count", n=n)
        if self.pending_review_ids:
            label += " · " + tr("api.queue") + ": " + str(len(self.pending_review_ids))
        self.count_lbl.set_label(label)

    # -- data --
    def reload(self, select_id: int | None = None):
        keep = select_id or self.selected_id
        child = self.listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.listbox.remove(child)
            child = nxt
        target = None
        nations = set()
        self.pending_review_ids = {r["vehicle_id"] for r in self.store.conn.execute(
            "SELECT vehicle_id FROM api_match_reviews WHERE decision='pending'")}
        for v in self.store.vehicles():
            row = LeakRow(v, bool(self.prev_seen) and v["status"] in ("unused", "leaked") and v["tracked_at"] > self.prev_seen,
                          has_api_review=v["id"] in self.pending_review_ids)
            self.listbox.append(row)
            nations.add(v["nation"])
            if v["id"] == keep:
                target = row
        # nation filter list
        self._updating_filters = True
        self.vals_nation = [None] + sorted(nations, key=nation_key)
        self.dd_nation.set_model(Gtk.StringList.new(
            [tr("all.nations")] + [nation_display(n) for n in self.vals_nation[1:]]))
        sel = self.vals_nation.index(self.f_nation) if self.f_nation in self.vals_nation else 0
        self.dd_nation.set_selected(sel)
        self.f_nation = self.vals_nation[sel]
        self._updating_filters = False
        self.refilter()
        if target is not None:
            self.listbox.select_row(target)
        else:
            self.selected_id = None
            self.detail_stack.set_visible_child_name("empty")

    def on_row_selected(self, _lb, row):
        if row is None:
            return
        self.selected_id = row.v["id"]
        self.show_detail(self.selected_id)

    # -- detail panel --
    def show_detail(self, vid: int):
        v = self.store.vehicle(vid)
        if not v:
            self.detail_stack.set_visible_child_name("empty")
            return

        clamp = Adw.Clamp(maximum_size=820)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        _margins(page, 20)
        clamp.set_child(page)

        # Hero: name, status and provenance are immediately readable.
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        hero.add_css_class("detail-hero")
        hero.append(_label(v["name"], css="title-1", wrap=True))
        badges = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        badges.set_homogeneous(False)
        badges.append(_badge(status_label(v["status"]), STATUS_CLASS[v["status"]]))
        src = tr("src." + v["source"]) + (tr("src.leaked_suffix") if v["origin"] == "leaked" else "")
        badges.append(_badge(src, "badge-source"))
        if v["origin"] == "unused":
            badges.append(_badge(tr("group.unused_assets"), "badge-source"))
        hero.append(badges)
        page.append(hero)

        # Main image stays prominent but does not dominate the information.
        local = v.get("image_path")
        if local and Path(local).is_file():
            page.append(self._picture(local, 680, 360))
        elif v["image_url"]:
            if vid in self._failed:
                miss = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                miss.append(_label(tr("d.image_unavailable"), css="dim-label"))
                link = Gtk.Button(label=tr("d.src_image"))
                link.connect("clicked", lambda *_: Gtk.UriLauncher.new(v["image_url"]).launch(self, None, None))
                miss.append(link)
                page.append(miss)
            else:
                load = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                load.append(Gtk.Spinner(spinning=True))
                load.append(_label(tr("d.image_loading"), css="dim-label"))
                page.append(load)
                self.fetch_image_async(vid)

        def section(title):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            card.add_css_class("detail-card")
            card.append(_label(title, css="detail-section-title"))
            page.append(card)
            return card

        def add_grid(card, rows):
            grid = Gtk.Grid(column_spacing=20, row_spacing=10)
            for i, (key, value) in enumerate(rows):
                key_label = _label(key, css="detail-meta-label", wrap=True)
                value_label = _label(str(value) if value not in (None, "") else "—", wrap=True)
                value_label.add_css_class("detail-value")
                value_label.set_selectable(True)
                grid.attach(key_label, 0, i, 1, 1)
                grid.attach(value_label, 1, i, 1, 1)
            card.append(grid)

        overview = section(tr("d.overview"))
        add_grid(overview, [
            (tr("d.nation"), nation_display(v["nation"])),
            (tr("d.category"), category_display(v["category"])),
            (tr("d.version"), v["release_version"] or ("—" if v["status"] != "added_to_game" else tr("d.unknown"))),
            (tr("d.first"), " · ".join(x for x in (v["first_seen_date"], v["first_seen_version"]) if x) or "—"),
            (tr("d.changed"), v["status_changed_at"][:16].replace("T", " ")),
            (tr("d.note"), v["note"] or "—"),
        ])

        provenance = section(tr("d.provenance"))
        source_id = v.get("uid") or "—"
        origin_label = tr("src.leaked_suffix").strip(" ·") if v["origin"] == "leaked" else (
            tr("group.unused_assets") if v["origin"] == "unused" else "—")
        add_grid(provenance, [
            (tr("d.source"), src),
            (tr("d.origin"), origin_label),
            (tr("d.record_id"), f'#{v["id"]}'),
            (tr("d.source_id"), source_id),
            (tr("d.tracked"), v["tracked_at"][:16].replace("T", " ")),
            (tr("d.updated"), v["status_changed_at"][:16].replace("T", " ")),
        ])
        if v.get("image_url"):
            source_btn = Gtk.Button(label=tr("d.source_open"))
            source_btn.set_halign(Gtk.Align.START)
            source_btn.add_css_class("flat")
            source_btn.connect("clicked", lambda *_: Gtk.UriLauncher.new(v["image_url"]).launch(self, None, None))
            provenance.append(source_btn)

        api_review = self.store.api_review(vid)
        if api_review:
            review_box = section(tr("api.review_title"))
            review_box.append(_label(tr("api.review_desc"), wrap=True, css="dim-label"))
            review_box.append(_label(api_review["identifier"], wrap=True))
            country = WT_API_COUNTRIES.get(str(api_review.get("country") or "").lower(), api_review.get("country") or "—")
            vehicle_type = api_review.get("vehicle_type") or "—"
            review_box.append(_label(tr("api.country") + ": " + country, css="caption"))
            review_box.append(_label(tr("api.type") + ": " + vehicle_type, css="caption"))
            if api_review["version"]:
                review_box.append(_label(tr("api.version", version=api_review["version"]), css="caption"))
            if api_review["decision"] == "pending":
                review_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                accept_btn = Gtk.Button(label=tr("api.confirm"))
                accept_btn.add_css_class("suggested-action")
                accept_btn.connect("clicked", lambda *_: self.decide_api_match(vid, True))
                reject_btn = Gtk.Button(label=tr("api.reject"))
                reject_btn.add_css_class("destructive-action")
                reject_btn.connect("clicked", lambda *_: self.decide_api_match(vid, False))
                review_actions.append(accept_btn)
                review_actions.append(reject_btn)
                review_box.append(review_actions)
            else:
                decision_key = "api.confirmed" if api_review["decision"] == "confirmed" else "api.rejected"
                review_box.append(_label(tr(decision_key), css="caption"))
                undo_btn = Gtk.Button(label=tr("api.undo"))
                undo_btn.set_halign(Gtk.Align.START)
                undo_btn.connect("clicked", lambda *_: self.undo_api_match(vid))
                review_box.append(undo_btn)

        history = section(tr("d.activity"))
        events = self.store.events(vid)
        if events:
            for ev in events:
                line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                line.add_css_class("detail-timeline")
                line.append(_label(ev["ts"][:16].replace("T", " "), css="caption"))
                desc = _label(event_text(ev["text"]), wrap=True, css="caption")
                desc.set_hexpand(True)
                line.append(desc)
                history.append(line)
        else:
            history.append(_label(tr("d.timeline_empty"), css="dim-label"))

        shots = self.store.images(vid)
        gallery = section(tr("d.screens"))
        if shots:
            flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4,
                               column_spacing=8, row_spacing=8, homogeneous=True)
            for im in shots:
                flow.append(self._picture(im["path"], 180, 112))
            gallery.append(flow)
        else:
            gallery.append(_label(tr("d.gallery_empty"), css="dim-label"))

        # Actions only for manually managed records.
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_margin_top(4)
        if v["source"] == "manual" and v["status"] != "added_to_game":
            b = Gtk.Button(label=tr("btn.mark"))
            b.add_css_class("suggested-action")
            b.connect("clicked", lambda *_: self.mark_in_game(v))
            actions.append(b)
        if v["source"] == "manual":
            b = Gtk.Button(label=tr("btn.edit"))
            b.connect("clicked", lambda *_: self.open_editor(v))
            actions.append(b)
            b = Gtk.Button(label=tr("btn.delete"))
            b.add_css_class("destructive-action")
            b.connect("clicked", lambda *_: self.delete(v))
            actions.append(b)
        if actions.get_first_child() is not None:
            page.append(actions)

        self.detail_scroll.set_child(clamp)
        self.detail_stack.set_visible_child_name("detail")

    def _picture(self, path: str, width: int, height: int):
        """Image scaled to fit width x height; click opens the full-size file."""
        try:
            pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, width, height, True)
        except GLib.Error:
            return _label(tr("d.image_unavailable"), css="dim-label")
        pic = Gtk.Picture.new_for_paintable(Gdk.Texture.new_for_pixbuf(pix))
        pic.set_can_shrink(False)
        btn = Gtk.Button()
        btn.add_css_class("flat")
        btn.set_halign(Gtk.Align.START)
        btn.set_child(pic)
        btn.connect("clicked", lambda *_: Gtk.FileLauncher.new(Gio.File.new_for_path(path)).launch(self, None, None))
        return btn

    def fetch_image_async(self, vid: int):
        if vid in self._fetching:
            return
        self._fetching.add(vid)

        def work():
            ok = False
            try:
                ok = cache_vehicle_image(vid)
            except Exception:
                pass
            GLib.idle_add(self._image_ready, vid, ok)

        threading.Thread(target=work, daemon=True).start()

    def _image_ready(self, vid: int, ok: bool):
        self._fetching.discard(vid)
        if not ok:
            self._failed.add(vid)
        if self.selected_id == vid:
            self.show_detail(vid)
        return False

    # -- actions --
    def open_editor(self, vehicle):
        def saved(vid):
            self.reload(select_id=vid)
            self.toast(tr("t.saved"))
        VehicleEditor(self, self.store, vehicle, saved).present()

    def import_file(self):
        dlg = Gtk.FileDialog()
        dlg.set_title(tr("import.title"))
        flt = Gtk.FileFilter()
        flt.set_name(tr("import.filter"))
        flt.add_pattern("*.json")
        fs = Gio.ListStore.new(Gtk.FileFilter)
        fs.append(flt)
        dlg.set_filters(fs)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            try:
                added, skipped = self.store.import_leaks(Path(f.get_path()))
            except Exception as e:
                self.toast(tr("import.fail", err=str(e) or e.__class__.__name__))
                return
            self.reload()
            self.toast(tr("import.done", added=added, skipped=skipped))

        dlg.open(self, None, done)

    def decide_api_match(self, vid: int, accept: bool):
        self.store.decide_api_review(vid, accept)
        self.reload(select_id=vid)
        self.toast(tr("t.marked") if accept else tr("api.reject"))

    def undo_api_match(self, vid: int):
        def ok():
            if self.store.undo_api_review(vid):
                self.reload(select_id=vid)
                self.toast(tr("api.undo"))
        confirm(self, tr("api.undo"), tr("api.undo_desc"), tr("api.undo"), ok)

    def mark_in_game(self, v: dict):
        entry = Gtk.Entry(placeholder_text=tr("c.mark_ph"))

        def ok():
            self.store.mark_in_game(v["id"], entry.get_text().strip())
            self.reload(select_id=v["id"])
            self.toast(tr("t.marked"))
        confirm(self, tr("c.mark"), v["name"], tr("c.mark_ok"), ok, extra=entry)

    def delete(self, v: dict):
        def ok():
            self.store.delete(v["id"])
            self.selected_id = None
            self.reload()
            self.toast(tr("t.deleted"))
        body = tr("c.delete_synced") if v["source"] == "gszabi99" else tr("c.delete_manual")
        confirm(self, tr("c.delete", name=v["name"]), body, tr("c.delete_ok"), ok, destructive=True)

    # -- sync (background thread) --
    def start_sync(self):
        if self.syncing:
            return
        self.syncing = True
        self.sync_btn.set_sensitive(False)
        self.spinner.set_visible(True)
        self.spinner.start()
        threading.Thread(target=self._sync_worker, daemon=True).start()

    def _sync_worker(self):
        err = None
        try:
            run_sync(on_applied=lambda c: GLib.idle_add(self._sync_applied, c))
        except Exception as e:  # network, parsing, safeguard…
            err = str(e) or e.__class__.__name__
        GLib.idle_add(self._sync_done, err)

    def _sync_applied(self, counts):
        self.reload()
        self.toast(tr("sync.ok", counts=format_counts(counts)))
        fresh = counts["new"] + counts.get("feed_new", 0)
        if fresh and self.prev_seen:          # not on the very first sync
            note = Gio.Notification.new(tr("notif.title"))
            note.set_body(tr("notif.body", n=fresh))
            self.app.send_notification("new-leaks", note)
        in_game = counts.get("in_game", 0) + counts.get("feed_changed", 0)
        if in_game and self.prev_seen:        # leaks newly marked as in game by syncs
            note = Gio.Notification.new(tr("notif.status.title"))
            note.set_body(tr("notif.status.body", n=in_game))
            self.app.send_notification("status-updates", note)
        return False

    def _sync_done(self, err):
        self.syncing = False
        self.sync_btn.set_sensitive(True)
        self.spinner.stop()
        self.spinner.set_visible(False)
        self._failed.clear()
        if err:
            self.toast(tr("sync.fail", err=err))
        elif self.selected_id:
            self.show_detail(self.selected_id)   # images downloaded in the background may have arrived
        return False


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

