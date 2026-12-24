"""Shared UI helpers: labels, badges, dialogs, CSS."""
from __future__ import annotations

from . import Adw, Gio, GLib, Gtk

from ..i18n import tr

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
