"""Reusable UI widgets."""
from __future__ import annotations

from . import Gtk

from ..config import STATUS_CLASS
from ..i18n import status_label, tr
from .common import _badge, _label, _margins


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
        from datetime import date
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
