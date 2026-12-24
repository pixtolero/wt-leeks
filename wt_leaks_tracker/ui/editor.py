"""Vehicle add/edit dialog."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import Adw, GLib, Gio, Gtk

from ..config import CATEGORIES, DATA_DIR, NATIONS, UNKNOWN_NATION
from ..i18n import category_display, nation_display, tr
from ..store import Store
from .common import _escape_closes, _image_filters, _margins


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
