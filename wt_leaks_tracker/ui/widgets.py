"""Reusable UI widgets."""
from __future__ import annotations

from . import Gtk

from ..config import STATUS_CLASS
from ..i18n import category_display, nation_display, status_label, tr
from .common import _badge, _label, _margins

THUMB_SIZE = 48


class LeakRow(Gtk.ListBoxRow):
    def __init__(self, v: dict, is_new: bool = False, has_api_review: bool = False, updated: str = ""):
        """`updated` is set when the list is sorted by date: the row then names its own group."""
        super().__init__()
        self.v = v
        self.has_thumbnail = False
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        _margins(box, 8, 12)
        self.thumb = Gtk.Image.new_from_icon_name("image-x-generic-symbolic")
        self.thumb.set_size_request(THUMB_SIZE, THUMB_SIZE)
        self.thumb.add_css_class("dim-label")
        box.append(self.thumb)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        left.set_hexpand(True)
        left.set_valign(Gtk.Align.CENTER)
        left.append(_label(v["name"], ellipsize=True))
        subtitle = " · ".join((category_display(v["category"]), nation_display(v["nation"]),
                               tr("sub.updated", date=updated[:10]))) if updated else self.subtitle(v)
        left.append(_label(subtitle, css=["dim-label", "caption"], ellipsize=True))
        box.append(left)
        if is_new:
            box.append(_badge(tr("badge.new"), "badge-new"))
        if has_api_review:
            box.append(_badge(tr("api.pending_badge"), "badge-leaked"))
        box.append(_badge(status_label(v["status"]), STATUS_CLASS[v["status"]]))
        self.set_child(box)

    def set_thumbnail(self, texture):
        self.thumb.set_from_paintable(texture)
        self.thumb.set_pixel_size(THUMB_SIZE)
        self.thumb.remove_css_class("dim-label")
        self.has_thumbnail = True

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
