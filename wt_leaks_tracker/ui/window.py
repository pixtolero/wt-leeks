"""Main leak tracking window."""
from __future__ import annotations

import threading
from collections import deque
from pathlib import Path

from . import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk

from ..config import (
    CATEGORIES,
    STATUS_CLASS,
)
from ..i18n import (
    category_display,
    event_text,
    nation_display,
    status_label,
    tr,
)
from ..images import cache_vehicle_image
from ..matching import _plain
from ..store import Store, category_key, nation_key
from ..sync import format_counts, run_sync
from ..wtapi import WT_API_COUNTRIES
from ..util import linkify, now
from .common import CSS, _badge, _label, _margins, confirm
from .editor import VehicleEditor
from .settings import SettingsWindow
from .widgets import THUMB_SIZE, LeakRow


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
        self.sort_mode = "recent" if self.store.get_setting("sort") == "recent" else "group"
        self.updated: dict[int, str] = {}
        self._thumb_cache: dict[str, object] = {}
        self._thumb_queue: deque = deque()
        self._thumb_source = 0
        self.set_title(tr("app.title"))
        self.set_default_size(1240, 800)
        self._load_css()

        self.overlay = Adw.ToastOverlay()
        tv = Adw.ToolbarView()

        # title bar: add, import | search | sync, settings
        hb = Adw.HeaderBar()
        self.search = Gtk.SearchEntry(placeholder_text=tr("search.ph"), hexpand=True)
        self.search.set_size_request(360, -1)
        self.search.connect("search-changed", lambda *_: self.refilter())
        hb.set_title_widget(self.search)
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text=tr("tip.add") + " (Ctrl+N)")
        add.connect("clicked", lambda *_: self.open_editor(None))
        hb.pack_start(add)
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
        self.dd_sort = Gtk.DropDown.new_from_strings([tr("sort.group"), tr("sort.recent")])
        self.dd_sort.set_selected(1 if self.sort_mode == "recent" else 0)
        self.dd_sort.connect("notify::selected", self._on_sort_changed)
        fb.append(self.dd_sort)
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
        self._add_shortcuts()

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

    def _add_shortcuts(self):
        ctl = Gtk.ShortcutController()
        for accel, action in (("<Control>n", lambda: self.open_editor(None)),
                              ("<Control>f", self.search.grab_focus)):
            def run(*_, action=action):
                # not on top of a confirmation dialog
                if hasattr(self, "get_visible_dialog") and self.get_visible_dialog() is not None:
                    return False
                action()
                return True
            ctl.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string(accel),
                                              Gtk.CallbackAction.new(run)))
        self.add_controller(ctl)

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

    def _on_sort_changed(self, dd, _pspec):
        self.sort_mode = "recent" if dd.get_selected() == 1 else "group"
        self.store.set_setting("sort", self.sort_mode)
        self.reload()

    def _updated_at(self, v: dict) -> str:
        return max(self.updated.get(v["id"], ""), v["status_changed_at"])

    def _sort(self, a, b) -> int:
        if self.sort_mode == "recent":      # newest first
            ra, rb = (self._updated_at(a.v), a.v["id"]), (self._updated_at(b.v), b.v["id"])
            return (rb > ra) - (rb < ra)
        ka = (category_key(a.v["category"]), nation_key(a.v["nation"]), a.v["name_norm"])
        kb = (category_key(b.v["category"]), nation_key(b.v["nation"]), b.v["name_norm"])
        return (ka > kb) - (ka < kb)

    def _header(self, row, before):
        key = (row.v["category"], row.v["nation"])
        if self.sort_mode == "recent":
            row.set_header(None)
        elif before is None or (before.v["category"], before.v["nation"]) != key:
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
        self.updated = self.store.last_updates()
        for v in self.store.vehicles():
            row = LeakRow(v, bool(self.prev_seen) and v["status"] in ("unused", "leaked") and v["tracked_at"] > self.prev_seen,
                          has_api_review=v["id"] in self.pending_review_ids,
                          updated=self._updated_at(v) if self.sort_mode == "recent" else "")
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
        self._queue_thumbnails()
        if target is not None:
            self.listbox.select_row(target)
        else:
            self.selected_id = None
            self.detail_stack.set_visible_child_name("empty")

    # -- list thumbnails, decoded one at a time so the window stays responsive --
    def _queue_thumbnails(self):
        shots = self.store.thumbnails()
        images = {v["id"]: v["image_path"] for v in self.store.vehicles()}
        self._thumb_queue.clear()
        child = self.listbox.get_first_child()
        while child is not None:
            if isinstance(child, LeakRow) and not child.has_thumbnail:
                main = images.get(child.v["id"])
                path = main if main and Path(main).is_file() else shots.get(child.v["id"])
                if path:
                    self._thumb_queue.append((child, path))
            child = child.get_next_sibling()
        if self._thumb_queue and not self._thumb_source:
            self._thumb_source = GLib.idle_add(self._load_next_thumbnail)

    def _load_next_thumbnail(self):
        if not self._thumb_queue:
            self._thumb_source = 0
            return False
        row, path = self._thumb_queue.popleft()
        if path not in self._thumb_cache:
            try:
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, THUMB_SIZE * 2, THUMB_SIZE * 2, True)
                self._thumb_cache[path] = Gdk.Texture.new_for_pixbuf(pix)
            except GLib.Error:
                self._thumb_cache[path] = None
        if self._thumb_cache[path] is not None:
            row.set_thumbnail(self._thumb_cache[path])
        return True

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

        def add_grid(card, rows, linked=()):
            grid = Gtk.Grid(column_spacing=20, row_spacing=10)
            for i, (key, value) in enumerate(rows):
                key_label = _label(key, css="detail-meta-label", wrap=True)
                value_label = _label(str(value) if value not in (None, "") else "—", wrap=True)
                value_label.add_css_class("detail-value")
                value_label.set_selectable(True)
                if key in linked and value:
                    value_label.set_wrap_mode(2)  # Pango.WrapMode.WORD_CHAR: long addresses must wrap
                    value_label.set_markup(linkify(str(value)))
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
        ], linked=(tr("d.note"),))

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
                picture = self._picture(im["path"], 180, 112)
                flow.append(self._removable(picture, vid, im["id"]) if v["source"] == "manual" else picture)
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

    def _removable(self, picture, vid: int, image_id: int):
        """A screenshot with a button to remove it. Feed screenshots would come back at the next sync."""
        overlay = Gtk.Overlay(halign=Gtk.Align.START, valign=Gtk.Align.START)
        overlay.set_child(picture)
        button = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text=tr("tip.remove_shot"),
                            halign=Gtk.Align.END, valign=Gtk.Align.START)
        button.add_css_class("osd")
        button.add_css_class("circular")
        button.connect("clicked", lambda *_: self.remove_screenshot(vid, image_id))
        overlay.add_overlay(button)
        return overlay

    def remove_screenshot(self, vid: int, image_id: int):
        def ok():
            self.store.remove_image(image_id)
            self.reload(select_id=vid)
        confirm(self, tr("c.remove_shot"), tr("c.remove_shot_body"), tr("c.remove"), ok, destructive=True)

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
        if ok:
            self._queue_thumbnails()
        else:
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
        else:                                    # images downloaded in the background may have arrived
            self._queue_thumbnails()
            if self.selected_id:
                self.show_detail(self.selected_id)
        return False
