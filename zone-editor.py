#!/usr/bin/env python3
"""
zone-editor.py — a visual zone grid editor for zone-tiler (Cinnamon, X11).

What it does:
  * shows the work area of the monitor and the zones at natural scale;
  * a zone can be dragged with the mouse, pulled by the edge/corner — size;
  * double click on empty space — a new zone, Delete — remove;
  * snapping to the screen edges, to other zones and to the 1/4, 1/3, 1/2, 2/3, 3/4 lines;
  * layout templates (2 columns, 1+2, 2×2, 3 columns, main + stack);
  * a set of zones per monitor: its own (`[zones:<output>]`) or the shared `[zones]`;
  * saving to zones.conf and registering the Cinnamon hotkeys;
  * binding a profile to a screen (`[monitors]`) and to a workspace (`[workspaces]`);
  * a gallery of ready-made layouts ("Work", "Cinema", "Stream", …): a choice
    creates a profile from the `gallery/` catalog instead of drawing a grid from scratch;
  * the "Place the active window into the selected zone" button — puts the active window into a zone at once.

Usage: zone-editor.py [--conf PATH] [--shot FILE.png]
"""

import argparse
from collections.abc import Mapping
import importlib.util
import math
import os
import re
import subprocess
import sys

import gi

try:
    import cairo
except ImportError:  # The editor still opens without the optional alpha backend.
    cairo = None

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
# PyGObject does not ship type-checking stubs — import without a check.
from gi.repository import Gdk, Gtk, Pango, PangoCairo  # noqa: E402  # type: ignore

import zone_geom as geom  # noqa: E402
import zone_menu  # noqa: E402  (the thumbnails and the counts of the layout menus)
import zone_theme  # noqa: E402  (one palette for every surface: theme.conf next to zones.conf)
import zone_units as zu  # noqa: E402
from zone_config import (  # noqa: E402
    GalleryError,
    MONITORS_SECTION,
    MONITOR_OFFLINE_NOTE,
    MONITOR_SHARED,
    WORKSPACE_SHARED,
    WORKSPACES_SECTION,
    Zone,
    describe_layout_source,
    gallery_layouts,
    install_gallery_layout,
    list_profiles,
    load_extra_sections,
    load_gallery_layout,
    load_monitor_map,
    load_workspace_map,
    load_zone_sets,
    load_zones,
    missing_rule_targets,
    monitor_dialog_rows,
    profile_path,
    profiles_overview,
    read_profile,
    remove_profile,
    sanitize_name,
    sanitize_profile_name,
    save_monitor_map,
    save_profile,
    save_workspace_map,
    unique_name,
    workspace_dialog_rows,
    zt,
)
from zone_i18n import _  # noqa: E402  (the interface strings and their translation live there too)

HERE = os.path.dirname(os.path.abspath(__file__))
ZONEBIN = os.path.join(HERE, "zone-tiler.py")
HOTKEYS = os.path.join(HERE, "setup-hotkeys.py")


def _setup_hotkeys_module():
    """`setup-hotkeys.py` as a module: its file name is not a Python identifier."""
    spec = importlib.util.spec_from_file_location("zone_editor_setup_hotkeys", HOTKEYS)
    if spec is None or spec.loader is None:
        raise ImportError(HOTKEYS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def shortcut_overview(items, native=None, module=None):
    """The read-only facts of a shortcut plan: `(entries, duplicates, conflicts)`.

    ``items`` is :func:`setup-hotkeys.planned` — the saved file, never the canvas
    draft. ``entries`` are `(name, binding)` pairs, without the commands;
    ``duplicates`` are GridSnap bindings used by more than one shortcut;
    ``conflicts`` are muffin's native ``push-tile-*`` move collisions
    (:func:`setup-hotkeys.conflicts_with_push_tile`). ``native`` substitutes
    muffin's bindings in tests; ``conflicts`` is ``None`` when they could not be read.
    """
    module = module or _setup_hotkeys_module()
    entries = [(name, binding) for name, binding, _command in items]
    duplicates = module.duplicate_bindings(items)
    try:
        conflicts = module.conflicts_with_push_tile(items, native)
    except OSError:
        conflicts = None
    return entries, duplicates, conflicts

# The canvas paints from the theme of the window (`Editor.theme`) — the same tokens as the picker
# and the tab strip; without `theme.conf` these are the colours the editor always had.


CONF = zt.default_conf()

# Thumbnails of the layout menus, in logical pixels: a template tile, a profile row, a
# gallery card. The picture is the shape of the set, so the sizes only have to stay
# readable — the geometry itself comes from `zone_menu.thumb_rects`.
TEMPLATE_THUMB = (104, 60)
PROFILE_THUMB = (76, 42)
GALLERY_THUMB = (96, 54)


def desktops_count():
    """The number of workspaces from ``_NET_NUMBER_OF_DESKTOPS``, or ``None``.

    Read only when the dialog is opened: the property is changed by the Cinnamon
    settings, and there is no point in keeping it in the status line.
    """
    try:
        out = subprocess.check_output(
            ["xprop", "-root", "_NET_NUMBER_OF_DESKTOPS"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return None
    found = re.search(r"=\s*(\d+)", out)
    return int(found.group(1)) if found else None


def templates():
    Q = "q"

    def mk(spec):
        out = []
        for i, (name, x, y, w, h) in enumerate(spec, start=1):
            out.append(Zone(name, x, y, w, h, f"<Super><Alt>{i}"))
        return out

    return {
        _("2 columns"): mk([("left", 0, 0, 0.5, 1), ("right", 0.5, 0, 0.5, 1)]),
        "1 + 2": mk([
            ("main", 0, 0, 0.5, 1), ("tr", 0.5, 0, 0.5, 0.5), ("br", 0.5, 0.5, 0.5, 0.5),
        ]),
        "2 × 2": mk([
            (f"{Q}1", 0, 0, 0.5, 0.5), (f"{Q}2", 0.5, 0, 0.5, 0.5),
            (f"{Q}3", 0, 0.5, 0.5, 0.5), (f"{Q}4", 0.5, 0.5, 0.5, 0.5),
        ]),
        _("3 columns"): mk([
            ("left", 0, 0, 1 / 3, 1), ("mid", 1 / 3, 0, 1 / 3, 1), ("right", 2 / 3, 0, 1 / 3, 1),
        ]),
        _("main + stack"): mk([
            ("main", 0, 0, 0.66, 1), ("r1", 0.66, 0, 0.34, 1 / 3),
            ("r2", 0.66, 1 / 3, 0.34, 1 / 3), ("r3", 0.66, 2 / 3, 0.34, 1 / 3),
        ]),
        _("blank slate"): [],
    }


# ---------------------------------------------------------- shortcuts

# The capture dialog accepts Ctrl, Alt or Super plus a real key; Shift may accompany.
_SHORTCUT_REQUIRED = (
    Gdk.ModifierType.CONTROL_MASK
    | Gdk.ModifierType.MOD1_MASK
    | Gdk.ModifierType.SUPER_MASK
)
_SHORTCUT_ALLOWED = Gdk.ModifierType.SHIFT_MASK | _SHORTCUT_REQUIRED
# X11 reports the Windows/Super key as Mod4; the editor stores it as Super.
_SHORTCUT_EVENT_MODS = _SHORTCUT_ALLOWED | Gdk.ModifierType.MOD4_MASK

_MODIFIER_ALIASES = {
    "ctrl": Gdk.ModifierType.CONTROL_MASK,
    "control": Gdk.ModifierType.CONTROL_MASK,
    "primary": Gdk.ModifierType.CONTROL_MASK,
    "alt": Gdk.ModifierType.MOD1_MASK,
    "mod1": Gdk.ModifierType.MOD1_MASK,
    "option": Gdk.ModifierType.MOD1_MASK,
    "shift": Gdk.ModifierType.SHIFT_MASK,
    "super": Gdk.ModifierType.SUPER_MASK,
    "mod4": Gdk.ModifierType.SUPER_MASK,
    "win": Gdk.ModifierType.SUPER_MASK,
}

_MODIFIER_ORDER = (
    ("Shift", Gdk.ModifierType.SHIFT_MASK),
    ("Control", Gdk.ModifierType.CONTROL_MASK),
    ("Alt", Gdk.ModifierType.MOD1_MASK),
    ("Super", Gdk.ModifierType.SUPER_MASK),
)

_MODIFIER_KEYVALS = frozenset(
    getattr(Gdk, name)
    for name in (
        "KEY_Shift_L", "KEY_Shift_R", "KEY_Control_L", "KEY_Control_R",
        "KEY_Alt_L", "KEY_Alt_R", "KEY_Super_L", "KEY_Super_R",
        "KEY_Meta_L", "KEY_Meta_R", "KEY_Hyper_L", "KEY_Hyper_R",
        "KEY_Caps_Lock", "KEY_Shift_Lock", "KEY_Num_Lock",
        "KEY_ISO_Level3_Shift", "KEY_ISO_Level5_Shift", "KEY_Mode_switch",
        "KEY_Multi_key",
    )
    if hasattr(Gdk, name)
)

# GTK 3.24 exposes the label as accelerator_get_label; some typelibs call the
# same API accelerator_label.
_accelerator_label = getattr(Gtk, "accelerator_label", None) or Gtk.accelerator_get_label


def _canonical_mods(mods):
    """Only the modifiers a zone shortcut accepts; Mod4 means Super."""
    value = int(mods) & int(_SHORTCUT_EVENT_MODS)
    if value & int(Gdk.ModifierType.MOD4_MASK):
        value = (value & ~int(Gdk.ModifierType.MOD4_MASK)) | int(Gdk.ModifierType.SUPER_MASK)
    return Gdk.ModifierType(value)


def _shortcut_from_key(key, mods):
    """Canonical GTK name for a key press, or ``None`` if it is not a zone shortcut."""
    if not key or key in _MODIFIER_KEYVALS:
        return None
    mods = _canonical_mods(mods)
    if int(mods) & ~int(_SHORTCUT_ALLOWED):
        return None
    if not int(mods) & int(_SHORTCUT_REQUIRED):
        return None
    try:
        return Gtk.accelerator_name(key, mods) or None
    except Exception:
        return None


def _shortcut_tokens(text):
    """The words of ``<Control><Alt>2`` and ``ctrl+alt+2`` alike."""
    return [
        (match.group(1) if match.group(1) is not None else match.group(2)).strip()
        for match in re.finditer(r"<([^<>]+)>|([^<>+]+)", text)
    ]


def normalize_shortcut(binding):
    """The canonical GTK spelling of a shortcut, or ``None`` if it is not usable.

    Both GTK's ``<Control><Alt>2`` form and the free-form ``ctrl+alt+2`` form are
    accepted: modifier order and case do not matter. A zone shortcut needs Ctrl,
    Alt or Super plus a real key; Shift may be added.
    """
    if not isinstance(binding, str):
        return None
    text = binding.strip()
    if not text:
        return None
    if text.startswith("<"):
        valid = re.fullmatch(r"(?:<[^<>]+>)+[^<>+\s]+", text)
    else:
        valid = re.fullmatch(r"(?:[^<>+\s]+\s*\+\s*)+[^<>+\s]+", text)
    if not valid:
        return None
    key_name = None
    mods = Gdk.ModifierType(0)
    for token in _shortcut_tokens(text):
        bits = _MODIFIER_ALIASES.get(token.lower())
        if bits is not None:
            mods = mods | bits
            continue
        if key_name is not None or not token:
            return None
        key_name = token
    if not key_name:
        return None
    spec = "".join(
        f"<{name}>" for name, bits in _MODIFIER_ORDER if int(mods) & int(bits)
    ) + key_name
    try:
        key, parsed_mods = Gtk.accelerator_parse(spec)
    except Exception:
        return None
    if not key:
        return None
    return _shortcut_from_key(key, parsed_mods)


def shortcut_text(binding):
    """Readable accelerator text for the list and the inspector.

    Valid GTK spellings and the free-form variant render through the accelerator
    label; a legacy value that parses as neither is shown as written instead of
    being lost.
    """
    if not isinstance(binding, str):
        return ""
    text = binding.strip()
    if not text:
        return ""
    key = 0
    mods = Gdk.ModifierType(0)
    try:
        key, mods = Gtk.accelerator_parse(text)
    except Exception:
        pass
    if key:
        try:
            return _accelerator_label(key, mods)
        except Exception:
            pass
    canonical = normalize_shortcut(text)
    if canonical:
        try:
            key, mods = Gtk.accelerator_parse(canonical)
        except Exception:
            key = 0
        if key:
            try:
                return _accelerator_label(key, mods)
            except Exception:
                pass
    return text


# ------------------------------------------------------- rule checking

DANGLING_SHOWN = 3  # how many dangling rules to list in the status, the rest by count


def _dangling_rules_status(dangling):
    """Status text: why we are not saving and which rules are in the way."""
    shown = ", ".join(f"{sel} → {zone}" for sel, zone in dangling[:DANGLING_SHOWN])
    rest = len(dangling) - DANGLING_SHOWN
    if rest > 0:
        return _(
            "not saving: rules from [rules] refer to missing zones - {shown} and {rest} more. Restore the zones or fix [rules] in zones.conf."
        ).format(shown=shown, rest=rest)
    return _(
        "not saving: rules from [rules] refer to missing zones - {shown}. Restore the zones or fix [rules] in zones.conf."
    ).format(shown=shown)


# -------------------------------------------------------------- drawing


def rounded_path(cr, x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def small_attrs(points=9, bold=False):
    """Pango attributes for the line under a name: one step below the body text."""
    attrs = Pango.AttrList()
    if bold:
        attrs.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
    attrs.insert(Pango.attr_size_new(int(points * Pango.SCALE)))
    return attrs


class Canvas(Gtk.DrawingArea):
    MARGIN = 26

    def __init__(self, editor, *, desktop=False, translucent=False):
        super().__init__()
        self.editor = editor
        self.desktop = desktop
        self.translucent = translucent
        if not desktop:
            self.set_size_request(680, 460)
        self.set_can_focus(True)
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.KEY_PRESS_MASK
            | Gdk.EventMask.SMOOTH_SCROLL_MASK
        )
        self.connect("draw", self.on_draw)
        self.drag = None  # (index, mode, edges, start_rect, start_frac)
        self.drag_feedback = None  # (guides, cursor fractions, size in physical pixels)
        self.connect("grab-broken-event", self.on_drag_grab_broken)
        self.hover = (None, "")

    # ---- geometry (the maths lives in zone_geom, without GTK)

    def screen_rect(self):
        a = self.get_allocation()
        if self.desktop:
            return (0, 0, max(1, a.width), max(1, a.height))
        return geom.screen_rect(a.width, a.height, self.editor.workarea(), self.MARGIN)

    def to_px(self, z):
        return geom.to_px(self.screen_rect(), z)

    def to_frac(self, px, py):
        return geom.to_frac(self.screen_rect(), px, py)

    def hit(self, px, py):
        return geom.hit_test(
            px, py, self.screen_rect(), self.editor.zones,
            selected=getattr(self.editor, "selected", None),
        )

    # ---- events

    def on_draw(self, widget, cr):
        theme = self.editor.theme
        cr.save()
        if self.translucent:
            cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(*theme.rgb("bg"), 0.38 if self.translucent else 1)
        cr.paint()
        cr.restore()

        sx, sy, sw, sh = self.screen_rect()
        if not self.desktop:
            # The preview has its own frame; on the desktop the monitor is the frame.
            rounded_path(cr, sx - 6, sy - 6, sw + 12, sh + 12, theme.radius)
            cr.set_source_rgb(*theme.rgb("bg_panel"))
            cr.fill_preserve()
            cr.set_line_width(1)
            cr.set_source_rgba(*theme.rgb("border"), 0.9)
            cr.stroke()

        # guide lines
        cr.set_line_width(1)
        for g in geom.GUIDES[1:-1]:
            cr.set_source_rgba(*theme.rgb("fg"), 0.05)
            cr.move_to(sx + g * sw, sy)
            cr.line_to(sx + g * sw, sy + sh)
            cr.move_to(sx, sy + g * sh)
            cr.line_to(sx + sw, sy + g * sh)
            cr.stroke()

        zones = self.editor.zones
        selected = self.editor.selected
        apps = self.zone_apps()
        # large zones are drawn first, small ones on top — so the labels are not lost
        order = sorted(range(len(zones)), key=lambda i: zones[i].w * zones[i].h, reverse=True)
        for i in order:
            z = zones[i]
            x, y, w, h = self.to_px(z)
            if i == selected:
                fill = (*theme.rgb("accent"), 0.10)
                stroke = (*theme.rgb("accent"), 1.0)
                width = 1.8
            else:
                fill = (*theme.rgb("fg"), 0.04)
                stroke = (*theme.rgb("border"), 0.9)
                width = 1.0
            rounded_path(cr, x + 1.5, y + 1.5, max(1, w - 3), max(1, h - 3), max(0, theme.radius - 2))
            cr.set_source_rgba(*fill)
            cr.fill_preserve()
            cr.set_line_width(width)
            cr.set_source_rgba(*stroke)
            cr.stroke()
            cr.save()
            cr.rectangle(x + 2, y + 2, max(1, w - 4), max(1, h - 4))
            cr.clip()
            self.draw_label(cr, z, x, y, w, h, apps.get(z.name))
            cr.restore()

        # the work area frame
        cr.set_line_width(1.4)
        cr.set_source_rgba(*theme.rgb("border"), 0.9)
        cr.rectangle(sx, sy, sw, sh)
        cr.stroke()

        self.draw_drag_feedback(cr, sx, sy, sw, sh)
        if self.desktop:
            return False

        # legend: one short line; the monitor and its size live in the header chip
        cr.set_source_rgba(*theme.rgb("fg_muted"), 1)
        lay = widget.create_pango_layout(
            _("Drag a zone · resize from an edge · double-click to add")
        )
        lay.set_font_description(Pango.FontDescription(theme.font_desc(9)))
        cr.move_to(sx, sy + sh + 8)
        PangoCairo.show_layout(cr, lay)

    def draw_drag_feedback(self, cr, sx, sy, sw, sh):
        """Draw the active snap marks and a single size chip while dragging."""
        if self.drag_feedback is None:
            return
        guides, (fx, fy), (pixels_w, pixels_h) = self.drag_feedback
        theme = self.editor.theme
        cr.save()
        cr.rectangle(sx, sy, sw, sh)
        cr.clip()
        cr.set_source_rgba(*theme.rgb("accent"), 0.92)
        cr.set_line_width(1.5)
        cr.set_dash([5.0, 3.0])
        for axis, value in guides:
            if axis == "x":
                x = sx + value * sw
                cr.move_to(x, sy)
                cr.line_to(x, sy + sh)
            else:
                y = sy + value * sh
                cr.move_to(sx, y)
                cr.line_to(sx + sw, y)
        cr.stroke()
        cr.set_dash([])

        layout = self.create_pango_layout(_("{} × {} px").format(pixels_w, pixels_h))
        layout.set_font_description(Pango.FontDescription(theme.font_desc(10, bold=True)))
        tw, th = layout.get_pixel_size()
        pad_x, pad_y, offset = 8, 5, 15
        w, h = tw + 2 * pad_x, th + 2 * pad_y
        if w + 8 <= sw and h + 8 <= sh:
            cursor_x, cursor_y = sx + fx * sw, sy + fy * sh
            x, y = cursor_x + offset, cursor_y + offset
            if x + w > sx + sw - 4:
                x = cursor_x - offset - w
            if y + h > sy + sh - 4:
                y = cursor_y - offset - h
            x = min(max(x, sx + 4), sx + sw - w - 4)
            y = min(max(y, sy + 4), sy + sh - h - 4)
            rounded_path(cr, x, y, w, h, 6)
            cr.set_source_rgb(*theme.rgb("bg_panel"))
            cr.fill_preserve()
            cr.set_source_rgba(*theme.rgb("accent"), 0.80)
            cr.set_line_width(1)
            cr.stroke()
            cr.set_source_rgb(*theme.rgb("fg"))
            cr.move_to(x + pad_x, y + pad_y)
            PangoCairo.show_layout(cr, layout)
        cr.restore()

    def zone_apps(self):
        """Zone name -> saved app label for this canvas.

        The saved assignments are always visible, so the canvas needs no Preview
        click. Preview, when on, replaces the same entries with its more detailed
        map; the desktop edit overlay never gets app labels.
        """
        if self.desktop:
            return {}
        labels = {}
        resolve = getattr(self.editor, "this_desk_assignment_labels", None)
        if resolve is not None:
            labels = dict(resolve() or {})
        preview = getattr(self.editor, "this_desk_preview", None) or {}
        if preview:
            labels.update(preview)
        return labels

    def draw_label(self, cr, z, x, y, w, h, app=None):
        if w < 34 or h < 22:
            return
        theme = self.editor.theme
        narrow = w < 64
        pad = 6 if narrow else 9
        inner = max(8, w - 2 * pad)
        layout = self.create_pango_layout("")
        layout.set_width(int(inner * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_font_description(
            Pango.FontDescription(theme.font_desc(10 if narrow else 11, bold=True))
        )
        layout.set_text(z.name, -1)
        cr.set_source_rgba(*theme.rgb("fg"), 0.92)
        cr.move_to(x + pad, y + pad - 2)
        PangoCairo.show_layout(cr, layout)

        # The saved app of the zone, always on the main canvas (Preview supplies
        # its own map); a narrow zone keeps the row but shortens the text.
        row = pad + (14 if narrow else 16)
        app_shown = False
        if app and h >= row + 12:
            layout2 = self.create_pango_layout("")
            layout2.set_width(int(inner * Pango.SCALE))
            layout2.set_ellipsize(Pango.EllipsizeMode.END)
            layout2.set_font_description(Pango.FontDescription(theme.font_desc(9)))
            layout2.set_text(app, -1)
            cr.set_source_rgba(*theme.rgb("fg"), 0.78)
            cr.move_to(x + pad, y + row)
            PangoCairo.show_layout(cr, layout2)
            row += 14
            app_shown = True

        if z.binding and h > (row + 12 if app_shown else 46):
            layout3 = self.create_pango_layout("")
            layout3.set_width(int(inner * Pango.SCALE))
            layout3.set_ellipsize(Pango.EllipsizeMode.END)
            layout3.set_font_description(Pango.FontDescription(theme.font_desc(9)))
            layout3.set_text(shortcut_text(z.binding), -1)
            cr.set_source_rgba(*theme.rgb("fg_muted"), 1)
            cr.move_to(x + pad, y + row)
            PangoCairo.show_layout(cr, layout3)

    # ---- mouse

    def on_button_press(self, widget, ev):
        self.grab_focus()
        if getattr(ev, "button", 1) != 1:
            return False
        idx, mode, edges = self.hit(ev.x, ev.y)
        double = ev.type == Gdk.EventType._2BUTTON_PRESS
        if idx is None:
            if double:
                self.editor.add_zone_at(*self.to_frac(ev.x, ev.y))
            else:
                self.editor.select(None)
                self.queue_draw()
            return True
        self.editor.select(idx)
        if not double:
            self.begin_drag(idx, mode, edges, *self.to_frac(ev.x, ev.y))
        return True

    def on_motion(self, widget, ev):
        if self.drag is None:
            idx, mode, edges = self.hit(ev.x, ev.y)
            self.set_cursor(mode, edges)
            return False
        return self.drag_to(*self.to_frac(ev.x, ev.y))

    def on_button_release(self, widget, ev):
        if ev.button != 1:
            return False
        return self.end_drag()

    def on_drag_grab_broken(self, _widget, _event):
        self.end_drag()
        return False

    # ---- drag logic (separate from the events: that makes it testable)

    def begin_drag(self, index, mode, edges, fx, fy):
        z = self.editor.zones[index]
        self.drag = (index, mode, set(edges), z.copy(), (fx, fy))
        self.drag_feedback = None
        self.queue_draw()

    def drag_to(self, fx, fy):
        if self.drag is None:
            return False
        idx, mode, edges, start, start_f = self.drag
        if idx >= len(self.editor.zones):
            return self.end_drag()
        # A click or the first event at the press coordinate is not a drag.
        if self.drag_feedback is None and (fx, fy) == start_f:
            return True
        screen = self.screen_rect()
        z = self.editor.zones[idx]
        rect, guides = geom.drag_feedback(
            start, mode, edges, start_f, (fx, fy), self.editor.zones,
            geom.snap_tol(screen, "x"), geom.snap_tol(screen, "y"), skip=idx,
        )
        z.x, z.y, z.w, z.h = rect
        _x, _y, width, height = self.editor.workarea()
        self.drag_feedback = (guides, (fx, fy), (round(width * z.w), round(height * z.h)))
        self.editor.update_geom_label()
        self.editor.repaint_canvases()
        return True

    def cancel_drag(self):
        """Discard an unfinished gesture when the desktop editing window closes."""
        if self.drag is None:
            return
        idx, _mode, _edges, start, _start_f = self.drag
        self.drag = None
        self.drag_feedback = None
        if idx < len(self.editor.zones):
            zone = self.editor.zones[idx]
            zone.x, zone.y, zone.w, zone.h = start.x, start.y, start.w, start.h
            self.editor.update_geom_label()
        self.editor.repaint_canvases()

    def end_drag(self):
        if self.drag is None:
            return False
        idx, _mode, _edges, start, _start_f = self.drag
        self.drag = None
        self.drag_feedback = None
        if idx < len(self.editor.zones):
            z = self.editor.zones[idx]
            before = (start.x, start.y, start.w, start.h)
            after = (z.x, z.y, z.w, z.h)
            if self.editor.drag_history.record(self.editor.zones, z, before, after):
                self.editor.refresh_panel()
                self.editor.set_dirty(True)
        self.editor.repaint_canvases()
        return True

    def set_cursor(self, mode, edges):
        if mode == "resize":
            if {"l", "t"} <= edges or {"r", "b"} <= edges:
                name = "nwse-resize"
            elif {"r", "t"} <= edges or {"l", "b"} <= edges:
                name = "nesw-resize"
            elif edges & {"l", "r"}:
                name = "ew-resize"
            else:
                name = "ns-resize"
        elif mode == "move":
            name = "fleur"
        else:
            name = ""
        window = self.get_window()
        if window is None:
            return
        cache = getattr(self, "_cursors", None)
        if cache is None:
            cache = self._cursors = {}
        if name not in cache:
            cache[name] = Gdk.Cursor.new_from_name(self.get_display(), name) if name else None
        window.set_cursor(cache[name])

    # ---- keyboard

    def on_key_press(self, widget, ev):
        ed = self.editor
        step = 1 / 96 if ev.state & Gdk.ModifierType.SHIFT_MASK else 1 / 48
        if ev.keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            ed.remove_selected()
            return True
        if ev.keyval in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down):
            if ed.selected is None:
                return False
            z = ed.zones[ed.selected]
            dx = -step if ev.keyval == Gdk.KEY_Left else step if ev.keyval == Gdk.KEY_Right else 0
            dy = -step if ev.keyval == Gdk.KEY_Up else step if ev.keyval == Gdk.KEY_Down else 0
            resize = bool(ev.state & Gdk.ModifierType.CONTROL_MASK)
            z.x, z.y, z.w, z.h = geom.nudge((z.x, z.y, z.w, z.h), dx, dy, resize=resize)
            ed.refresh_panel()
            ed.set_dirty(True)
            ed.repaint_canvases()
            return True
        return False

    def on_scroll(self, widget, ev):
        # the mouse wheel changes the width of the selected zone
        if self.editor.selected is None:
            return False
        z = self.editor.zones[self.editor.selected]
        if ev.direction == Gdk.ScrollDirection.SMOOTH:
            d = 0.01 if ev.delta_y < 0 else -0.01
        else:
            d = 0.01 if ev.direction == Gdk.ScrollDirection.UP else -0.01
        z.x, z.y, z.w, z.h = geom.scroll_resize((z.x, z.y, z.w, z.h), d)
        self.editor.set_dirty(True)
        self.editor.update_geom_label()
        self.editor.repaint_canvases()
        return True


# ------------------------------------------------------------------- window


class Editor(Gtk.Window):
    def __init__(self, conf_path, theme=None):
        super().__init__(title=_("Gridsnap - window grid"))
        self.conf_path = conf_path
        self.theme = theme if theme is not None else self._load_editor_theme()
        self._providers = []
        provider = apply_theme(self, self.theme)
        if provider is not None:
            self._providers.append(provider)
        self.set_icon_name("gridsnap")
        # Monitors are keyed by output names: the name addresses the zone set `[zones:<output>]`.
        self.outputs = zt.monitor_outputs()
        self.monitors = [rect for _name, rect in self.outputs]
        self.fallback_area = self.monitors[0] if self.monitors else (0, 0, 1920, 1080)
        sets = load_zone_sets(conf_path)
        self.default_zones = [z.copy() for z in sets.get(None) or []]
        self.file_own = {name for name in sets if name is not None}
        self.sets = {name: zones for name, zones in sets.items() if name is not None}
        self.edited = set()
        if not self.default_zones:
            # A config made of nothing but monitor sections: the shared set is started from the first
            # monitor, otherwise saving would write an empty (and unreadable) [zones].
            for name in [name for name, _rect in self.outputs] + list(self.sets):
                if self.sets.get(name):
                    self.default_zones = [z.copy() for z in self.sets[name]]
                    break
        # The monitor whose canvas is the shared `[zones]` set itself: the first on screen without
        # its own section. Edits on it change the shared set instead of making a copy.
        self.default_monitor = next(
            (name for name, _rect in self.outputs if name not in self.sets), None
        )
        self.combo_entries = [(name, rect) for name, rect in self.outputs]
        self.combo_entries += [(name, None) for name in self.sets if name not in dict(self.outputs)]
        self.monitor_index = 0
        self.current_monitor = None
        self.zones = []
        self.drag_history = geom.DragHistory()
        self.extra_sections = load_extra_sections(conf_path)
        self.selected = None
        self.dirty = False
        # The profile the canvas was loaded from, if any: the mark in the Profiles menu.
        # Cleared by the first edit — a changed draft is nobody's profile any more.
        self.profile_source = None
        self.message = ""
        self._loading = False
        self._syncing_on_screen = False
        self._capturing = False
        self.desktop_window = None
        self.desktop_canvas = None
        self.desktop_on_screen_btn = None
        self._desktop_screen_handler = None
        # "This workspace" surface: the active workspace read from the existing backend,
        # its saved recipe, and the preview labels of the selected monitor's zones.
        # The saved assignment labels themselves are derived from the slots on draw.
        self.this_desk_preview = {}
        self.this_desk_workspace = None
        self.this_desk_slots = []
        self.this_desk_recipe_error = None
        self.this_desk_running = False
        self._this_desk_resetting = False
        self._this_desk_backend_value = None
        self._this_desk_names = None
        # Workspace editing: the header combo swaps the canvas between the shared layout
        # and the separate layout of one workspace. The desktop itself never changes.
        self.edit_workspace = None
        self.workspace_edit_count = desktops_count() or 1
        self.workspace_monitor_overrides = frozenset()
        self._shared_canvas_state = None
        self.set_default_size(1120, 700)
        self.set_border_width(10)
        self.connect("key-press-event", self.on_key)
        self.connect("destroy", self.close_desktop_edit)
        # Back in the window — the workspace may have been switched: update the workspace note
        # here, not in every update_status (that is an xprop call).
        self.connect("focus-in-event", self.on_focus)
        self.workspace_note = self.workspace_hint()
        self.build_ui()
        # Before any monitor is shown: render the note even when there is no monitor at all.
        self.update_layout_labels()
        if self.combo_entries:
            self.show_monitor(self.combo_entries[0][0])
        else:
            self.refresh_panel()
        self.repaint_canvases()
        self._this_desk_sync()

    # ---- layout

    def build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)
        root.pack_start(self.build_header(), False, False, 0)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        body.set_border_width(12)
        root.pack_start(body, True, True, 0)

        frame = Gtk.Frame()
        frame.set_shadow_type(Gtk.ShadowType.NONE)
        self.canvas = Canvas(self)
        self._wire_canvas(self.canvas)
        frame.add(self.canvas)
        body.pack_start(frame, True, True, 0)

        body.pack_start(self.build_sidebar(), False, False, 0)
        root.pack_start(self.build_status_bar(), False, False, 0)

    @staticmethod
    def _wire_canvas(canvas):
        canvas.connect("button-press-event", canvas.on_button_press)
        canvas.connect("button-release-event", canvas.on_button_release)
        canvas.connect("motion-notify-event", canvas.on_motion)
        canvas.connect("key-press-event", canvas.on_key_press)
        canvas.connect("scroll-event", canvas.on_scroll)

    def repaint_canvases(self):
        """Redraw both views of the draft, if the second one is open."""
        self.canvas.queue_draw()
        if self.desktop_canvas is not None:
            self.desktop_canvas.queue_draw()
        self._sync_quick_undo()

    # ---- layout widgets: the thumbnails and the rows of the Templates/Profiles menus

    def _thumb(self, zones, size):
        """A layout thumbnail: the set's rectangles drawn in a small box, from the theme tokens."""
        width, height = size
        area = Gtk.DrawingArea()
        area.set_size_request(width, height)
        area.connect("draw", self._draw_thumb, zones)
        return area

    def _draw_thumb(self, widget, cr, zones):
        """The frame plus the zone rectangles; an empty set is a dashed frame ("blank slate")."""
        a = widget.get_allocation()
        width, height = a.width, a.height
        theme = self.theme
        rounded_path(cr, 0.5, 0.5, max(1, width - 1), max(1, height - 1), 5)
        cr.set_line_width(1)
        if not zones:
            # An empty solid box would read as one zone; the dashed frame says "nothing here".
            cr.set_dash([4, 3])
            cr.set_source_rgba(*theme.rgba("fg_muted", 0.7))
            cr.stroke()
            cr.set_dash([])
            return False
        cr.set_source_rgba(*theme.rgba("border", 0.9))
        cr.stroke()
        for x, y, w, h in zone_menu.thumb_rects(zones, width, height):
            rounded_path(cr, x, y, w, h, 2)
            cr.set_source_rgba(*theme.rgba("fg", 0.10))
            cr.fill_preserve()
            cr.set_line_width(1)
            cr.set_source_rgba(*theme.rgba("fg", 0.35))
            cr.stroke()
        return False

    def _from_popover(self, popover, callback):
        """Close the menu before the action changes the canvas behind it."""
        if popover is not None:
            popover.popdown()
        callback()

    def _tile(self, title, zones, callback):
        """One template: the picture and its name, a flat button for the 2-column grid."""
        button = Gtk.Button()
        button.get_style_context().add_class("layout-tile")
        button.set_relief(Gtk.ReliefStyle.NONE)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.pack_start(self._thumb(zones, TEMPLATE_THUMB), False, False, 0)
        box.pack_start(Gtk.Label(label=title), False, False, 0)
        button.add(box)
        button.connect(
            "clicked",
            lambda _w: self._from_popover(getattr(self, "layouts_pop", None), callback),
        )
        return button

    def _layout_row(self, zones, title, meta, callback, active=False):
        """One profile: a thumbnail, the name, the counts and the "on the canvas" mark.

        ``meta`` is a list of lines: the counts and the bindings are split so neither is
        clipped by the width of a popover, and a profile without bindings keeps one line.
        """
        button = Gtk.Button()
        context = button.get_style_context()
        context.add_class("layout-row")
        if active:
            context.add_class("current")
        button.set_relief(Gtk.ReliefStyle.NONE)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.pack_start(self._thumb(zones, PROFILE_THUMB), False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        name = Gtk.Label(label=title, xalign=0)
        name.set_attributes(small_attrs(10, bold=True))
        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.set_max_width_chars(26)
        text.pack_start(name, False, False, 0)
        for line in meta:
            if not line:
                continue
            note = Gtk.Label(label=line, xalign=0)
            note.set_attributes(small_attrs())
            note.set_ellipsize(Pango.EllipsizeMode.END)
            note.set_max_width_chars(46)
            note.get_style_context().add_class("dim-label")
            text.pack_start(note, False, False, 0)
        box.pack_start(text, True, True, 0)
        if active:
            mark = Gtk.Label(label="✓")
            mark.get_style_context().add_class("layout-current-mark")
            box.pack_end(mark, False, False, 0)
        button.add(box)
        button.connect(
            "clicked",
            lambda _w: self._from_popover(getattr(self, "layouts_pop", None), callback),
        )
        return button

    def _menu_item(self, label, callback, style_class=None, icon=None):
        """One popover row: flat, left-aligned, with an optional leading icon."""
        button = Gtk.Button()
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.get_style_context().add_class("menu-row")
        if style_class:
            button.get_style_context().add_class(style_class)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        if icon is not None:
            box.pack_start(
                Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON), False, False, 0
            )
        box.pack_start(Gtk.Label(label=label, xalign=0), True, True, 0)
        button.add(box)
        button.connect("clicked", lambda _w: callback())
        return button

    def _profile_meta(self, row):
        """The counts under a profile name: one line of totals, one of bindings.

        Split rather than truncated: "Workspaces: 1–2" is the reason a profile exists, and
        a clipped ellipsis there costs more than the second line.
        """
        lines = [_("Zones: {}").format(row["total"])]
        if row["monitors"]:
            lines[0] += " · " + _("Monitor sets: {}").format(row["monitors"])
        bindings = []
        if row["rules"]:
            bindings.append(_("Rules: {}").format(row["rules"]))
        workspaces = zone_menu.compact_ranges(row["workspaces"])
        if workspaces:
            bindings.append(_("Workspaces: {}").format(workspaces))
        if row["outputs"]:
            # `[monitors]` comes back lowercased (ConfigParser), the chip names are the real
            # outputs: show the spelling the person sees in the monitor list.
            known = {name.casefold(): name for name, _rect in self.combo_entries}
            names = [known.get(output.casefold(), output) for output in row["outputs"]]
            bindings.append(_("Monitors: {}").format(", ".join(names)))
        if bindings:
            lines.append(" · ".join(bindings))
        return lines

    def _own_set_row(self):
        """The first row of Profiles: the file's own set for this monitor — the way back."""
        name = self.current_monitor
        if name is None or self.edit_workspace is not None:
            # A workspace layout has no shared "own set": the monitor sections are loaded
            # with the workspace itself and Save writes this workspace only.
            return None
        try:
            zones = load_zones(self.conf_path, monitor=name)
        except (SystemExit, ValueError, OSError):
            zones = []
        meta = [_("Zones: {}").format(len(zones)) + " · " + name]
        return self._layout_row(
            zones,
            _("Monitor's own set"),
            meta,
            self.revert_to_file,
            active=self.profile_source is None,
        )

    def revert_to_file(self):
        """Put the file's own set of this monitor back on the canvas.

        The way out of a profile draft: the zones, the rules and the exclusions come from
        `zones.conf` again. Unsaved edits of this monitor are dropped — that is what the
        "own set" means, and Save would otherwise write the profile back.
        """
        name = self.current_monitor
        before = geom.zone_set_signature(self.zones)
        try:
            zones = load_zones(self.conf_path, monitor=name)
            extra = load_extra_sections(self.conf_path, sections=["rules", "ignore"])
        except (SystemExit, ValueError, OSError) as exc:
            self.set_status(_("own set not read: {}").format(exc))
            return
        self.set_zones([z.copy() for z in zones])
        self.edited.discard(name)
        self._set_extra("rules", extra.get("rules"))
        self._set_extra("ignore", extra.get("ignore"))
        self.selected = 0 if self.zones else None
        self.select(self.selected)
        if before != geom.zone_set_signature(self.zones):
            self.set_dirty(True)
        self.profile_source = None
        self.repaint_canvases()
        self.set_status(_("monitor's own set: {} zones").format(len(self.zones)))

    def _set_extra(self, section, lines):
        """Replace one carried-over section: lines present — keep them, nothing — drop it."""
        if lines:
            self.extra_sections[section] = lines
        else:
            self.extra_sections.pop(section, None)

    def build_header(self):
        """Keep the current monitor, the layout chooser, and Save on one row."""
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        bar.get_style_context().add_class("editor-header")

        bar.pack_start(self._build_workspace_edit_combo(), False, False, 0)

        self.mon_combo = Gtk.ComboBoxText()
        for name, rect in self.combo_entries:
            if rect is None:
                # The [zones:<output>] section is left over from a previous connection — it
                # can be viewed and fixed, but not deleted.
                self.mon_combo.append_text(_("{} - not on screen").format(name))
            else:
                self.mon_combo.append_text(f"{name} — {rect[2]}×{rect[3]}")
        self.mon_combo.set_active(0 if self.combo_entries else -1)
        self.mon_combo.set_tooltip_text(_("The monitor whose set is on the canvas"))
        self.mon_combo.connect("changed", self.on_monitor_changed)
        bar.pack_start(self.mon_combo, False, False, 0)
        bar.pack_start(self.build_theme_chooser(), False, False, 0)
        bar.pack_start(self.build_layouts_menu(), False, False, 0)
        bar.pack_start(Gtk.Box(), True, True, 0)
        bar.pack_start(self.build_this_desk_menu(), False, False, 0)
        bar.pack_start(self.build_desktop_menu(), False, False, 0)

        self.on_screen_btn = Gtk.ToggleButton(label=_("On screen"))
        self.on_screen_btn.set_tooltip_text(_("Edit this monitor's draft on the desktop"))
        self.on_screen_btn.connect("toggled", self.on_on_screen_toggled)
        bar.pack_start(self.on_screen_btn, False, False, 0)

        self.quick_apps_btn = Gtk.Button(label=_("Applications"))
        self.quick_apps_btn.set_tooltip_text(_("The saved apps of the active workspace"))
        self.quick_apps_btn.connect("clicked", lambda _b: self.on_workspace_start())
        bar.pack_start(self.quick_apps_btn, False, False, 0)

        self.this_desk_preview_btn = Gtk.ToggleButton(label=_("Preview"))
        self.this_desk_preview_btn.set_tooltip_text(
            _("Show the saved apps of the selected monitor without starting them")
        )
        self.this_desk_preview_btn.connect("toggled", self._this_desk_preview_toggled)
        self.this_desk_preview_btn.set_sensitive(False)
        bar.pack_start(self.this_desk_preview_btn, False, False, 0)

        self.quick_undo_btn = Gtk.Button(label="↶")
        self.quick_undo_btn.set_tooltip_text(_("Undo the last zone drag (Ctrl+Z)"))
        self.quick_undo_btn.connect("clicked", lambda _b: self.undo_drag())
        self.quick_undo_btn.set_sensitive(False)
        bar.pack_start(self.quick_undo_btn, False, False, 0)

        self.save_btn = Gtk.Button(label=_("Save"))
        self.save_btn.set_tooltip_text(_("Save to zones.conf (Ctrl+S)"))
        self.save_btn.get_style_context().add_class("suggested-action")
        self.save_btn.connect("clicked", lambda _b: self.on_save())
        self.save_btn.set_sensitive(False)
        bar.pack_start(self.save_btn, False, False, 0)

        bar.pack_start(self.build_more_menu(), False, False, 0)
        return bar

    # ---- workspace editing: the same canvas, one saved workspace layout at a time

    def _build_workspace_edit_combo(self):
        """The Shared/Workspace switch: it changes the canvas only, never the desktop."""
        self.workspace_edit_combo = Gtk.ComboBoxText()
        self.workspace_edit_combo.append_text(_("Shared layout"))
        for number in range(self.workspace_edit_count):
            self.workspace_edit_combo.append_text(_("Workspace {}").format(number + 1))
        self.workspace_edit_combo.set_active(0)
        self.workspace_edit_combo.set_tooltip_text(
            _("The workspace whose layout is on the canvas; the desktop does not change")
        )
        self.workspace_edit_combo.connect("changed", self.on_edit_workspace_changed)
        return self.workspace_edit_combo

    def on_edit_workspace_changed(self, combo):
        if self._loading:
            return
        index = combo.get_active()
        workspace = None if index <= 0 else index - 1
        if not self.select_edit_workspace(workspace):
            self._sync_workspace_edit_combo()

    def _sync_workspace_edit_combo(self):
        combo = getattr(self, "workspace_edit_combo", None)
        if combo is None:
            return
        self._loading = True
        try:
            combo.set_active(0 if self.edit_workspace is None else self.edit_workspace + 1)
        finally:
            self._loading = False

    def select_edit_workspace(self, workspace):
        """Put one workspace's layout on the canvas (``None`` — the shared layout).

        Returns ``False`` when the switch was refused: a dirty draft has to be saved
        first, and an unreadable workspace layout leaves the canvas as it was.
        """
        if workspace is not None and (
            isinstance(workspace, bool)
            or not isinstance(workspace, int)
            or not 0 <= workspace < self.workspace_edit_count
        ):
            return False
        if workspace == self.edit_workspace:
            return True
        if getattr(self.canvas, "drag", None) is not None:
            self.canvas.end_drag()
        if self.dirty:
            self.set_status(_("Save changes before switching workspaces."))
            return False
        profile = None
        state = self._shared_canvas_state if workspace is None else None
        if state is not None:
            self._restore_canvas_state(state)
            profile = state["profile_source"]
            self._shared_canvas_state = None
            self.workspace_monitor_overrides = frozenset()
        else:
            try:
                from zone_config import load_workspace_editor_state

                sets, extra, profile, overrides = load_workspace_editor_state(
                    self.conf_path, workspace
                )
            except (ImportError, AttributeError, SystemExit, ValueError, OSError) as exc:
                self.set_status(_("Workspace layout not read: {}").format(exc))
                return False
            if self._shared_canvas_state is None:
                # Only a loaded workspace switches the canvas: a failed read leaves the
                # Shared state untouched, so it stays the one to keep aside.
                self._shared_canvas_state = self._canvas_state()
            sets = dict(sets or {})
            self.default_zones = [zone.copy() for zone in sets.pop(None, [])]
            self.sets = {
                name: [zone.copy() for zone in zones] for name, zones in sets.items()
            }
            self.file_own = set(self.sets)
            self.extra_sections = {
                name: list(lines) for name, lines in (extra or {}).items()
            }
            self.edited = set()
            self.workspace_monitor_overrides = frozenset(overrides or ())
            own = {str(name).casefold() for name in (overrides or ())}
            own |= {name.casefold() for name in self.sets}
            self.default_monitor = next(
                (name for name, _rect in self.combo_entries if name.casefold() not in own),
                None,
            )
        self.edit_workspace = workspace
        self.close_desktop_edit()
        self._this_desk_clear_preview()
        self.selected = None
        if self.combo_entries:
            self.show_monitor(self.current_monitor or self.combo_entries[0][0])
        else:
            self.zones = self.default_zones
            self.refresh_panel()
        self.profile_source = profile
        self.set_dirty(False)
        self._update_edit_mode_controls()
        self._this_desk_sync()
        self._sync_workspace_edit_combo()
        if workspace is None:
            self.set_status(_("Shared layout"))
        else:
            name = self.current_monitor
            notice = None
            if name is not None and name.casefold() in self.workspace_monitor_overrides:
                notice = _("{} keeps its own zones on workspace {}.").format(
                    name, workspace + 1
                )
            self.set_status(
                notice
                or _("Workspace {} layout; the desktop is not switched.").format(
                    workspace + 1
                )
            )
        return True

    _CANVAS_KEYS = (
        "default_zones", "sets", "file_own", "extra_sections",
        "edited", "profile_source", "default_monitor",
    )

    def _canvas_state(self):
        """The Shared canvas, kept aside while another workspace's layout is shown."""
        return {key: getattr(self, key) for key in self._CANVAS_KEYS}

    def _restore_canvas_state(self, state):
        for key, value in state.items():
            setattr(self, key, value)

    def _update_edit_mode_controls(self):
        """Live-desktop actions are off while a workspace layout is on the canvas.

        The passive grid stays available: it never looks at the canvas and projects the
        saved layout of the physically active workspace, whatever this editor selects.
        """
        editing = self.edit_workspace is not None
        for name in ("desktop_edit_item", "target_item", "test_item", "hotkeys_item"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.set_sensitive(not editing)

    # ---- the "This workspace" surface: the active workspace, its saved apps, preview, start

    def build_this_desk_menu(self):
        """One header surface for the active workspace and its saved apps.

        It only reports and previews. Start re-reads the saved recipe and leaves the
        launching to the existing backend; Configure opens the existing editor.
        """
        self.this_desk_btn = Gtk.MenuButton()
        self.this_desk_btn.set_label(_("This workspace"))
        self.this_desk_btn.get_style_context().add_class("layouts-toggle")
        self.this_desk_btn.set_tooltip_text(_("The saved apps of the active workspace"))
        self.this_desk_pop = Gtk.Popover()
        self.this_desk_btn.set_popover(self.this_desk_pop)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.set_border_width(8)

        self.this_desk_title = Gtk.Label(xalign=0)
        self.this_desk_title.set_line_wrap(True)
        self.this_desk_title.set_max_width_chars(44)
        self.this_desk_title.get_style_context().add_class("editor-heading")
        content.pack_start(self.this_desk_title, False, False, 0)

        self.this_desk_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_width(320)
        scroller.set_min_content_height(40)
        scroller.set_max_content_height(260)
        scroller.set_propagate_natural_height(False)
        scroller.add(self.this_desk_rows)
        content.pack_start(scroller, True, True, 0)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.this_desk_start_btn = Gtk.Button(label=_("Start"))
        self.this_desk_start_btn.set_tooltip_text(
            _("Open the saved apps missing from the active workspace")
        )
        self.this_desk_start_btn.get_style_context().add_class("suggested-action")
        self.this_desk_start_btn.connect("clicked", self._this_desk_start)
        actions.pack_start(self.this_desk_start_btn, False, False, 0)
        self.this_desk_configure_btn = Gtk.Button(label=_("Configure startup…"))
        self.this_desk_configure_btn.connect(
            "clicked",
            lambda _button: self._from_popover(self.this_desk_pop, self.on_workspace_start),
        )
        actions.pack_start(self.this_desk_configure_btn, False, False, 0)
        content.pack_start(actions, False, False, 0)

        self.this_desk_pop.add(content)
        self.this_desk_pop.connect("show", self._this_desk_rebuild)
        content.show_all()
        return self.this_desk_btn

    def _this_desk_backend(self):
        """The existing backend, imported lazily like Workspace startup does."""
        backend = self._this_desk_backend_value
        if backend is None:
            from zone_workspace_start_live import Backend

            backend = Backend(self.conf_path)
            self._this_desk_backend_value = backend
        return backend

    def _this_desk_context(self):
        """Read the workspace whose recipe is on the canvas and its saved apps."""
        backend = self._this_desk_backend()
        workspace = self.edit_workspace
        if workspace is None:
            try:
                workspace = backend.current()
            except Exception:
                workspace = None
        if isinstance(workspace, bool) or not isinstance(workspace, int) or workspace < 0:
            workspace = None
        error = None
        slots = []
        try:
            recipes = backend.load()
            if workspace is not None:
                slots = list(recipes.get(workspace, []))
        except Exception as exc:
            error = str(exc)
        return backend, workspace, slots, error

    def _this_desk_sync(self):
        """Refresh the context; drop a preview that no longer describes it."""
        _backend, workspace, slots, error = self._this_desk_context()
        before = [(slot.zone, slot.output, slot.app) for slot in self.this_desk_slots]
        after = [(slot.zone, slot.output, slot.app) for slot in slots]
        changed = (
            workspace != self.this_desk_workspace
            or error != self.this_desk_recipe_error
            or after != before
        )
        self.this_desk_workspace = workspace
        self.this_desk_slots = slots
        self.this_desk_recipe_error = error
        if changed or workspace is None or error is not None or not slots:
            self._this_desk_clear_preview()
        if changed and getattr(self, "canvas", None) is not None:
            # The canvas labels come from the slots; repaint even when Preview is off.
            self.repaint_canvases()
        self._this_desk_update_header()
        self._this_desk_update_actions()
        return changed

    def _this_desk_update_header(self):
        """Keep the workspace number and saved-app count visible while the popover is closed."""
        button = getattr(self, "this_desk_btn", None)
        if button is None:
            return
        workspace = self.this_desk_workspace
        if workspace is None or self.this_desk_recipe_error is not None:
            button.set_label(_("This workspace"))
            button.set_tooltip_text(_("The saved apps of the active workspace"))
            return
        count = len(self.this_desk_slots)
        button.set_label(_("{} apps").format(count))
        button.set_tooltip_text(
            _("Workspace {} · saved apps: {}").format(workspace + 1, count)
        )

    def _this_desk_ready(self):
        return (
            self.this_desk_workspace is not None
            and not self.this_desk_recipe_error
            and bool(self.this_desk_slots)
        )

    def _this_desk_preview_tooltip(self):
        """One distinct reason Preview is unavailable; the ready hint otherwise."""
        if self.this_desk_workspace is None:
            return _("Workspace unavailable")
        if self.this_desk_recipe_error is not None:
            return _("Saved apps could not be read: {}").format(
                self.this_desk_recipe_error
            )
        if not self.this_desk_slots:
            return "{}\n{}".format(
                _("No saved apps for this workspace."),
                _("Assign an application in Applications and save the recipe."),
            )
        return _("Show the saved apps of the selected monitor without starting them")

    def _this_desk_update_actions(self):
        ready = self._this_desk_ready()
        if getattr(self, "this_desk_preview_btn", None) is not None:
            self.this_desk_preview_btn.set_sensitive(ready)
            self.this_desk_preview_btn.set_tooltip_text(
                self._this_desk_preview_tooltip()
            )
        if getattr(self, "this_desk_start_btn", None) is not None:
            self.this_desk_start_btn.set_sensitive(
                ready and not self.this_desk_running and self.edit_workspace is None
            )
        if not ready:
            self._this_desk_clear_preview()

    def _this_desk_clear_preview(self):
        had_preview = bool(self.this_desk_preview)
        self.this_desk_preview = {}
        toggle = getattr(self, "this_desk_preview_btn", None)
        if toggle is not None and toggle.get_active():
            self._this_desk_resetting = True
            try:
                toggle.set_active(False)
            finally:
                self._this_desk_resetting = False
        if had_preview and getattr(self, "canvas", None) is not None:
            self.repaint_canvases()

    def _this_desk_app_names(self):
        """Desktop ID -> localized application name, read once from the backend."""
        if self._this_desk_names is not None:
            return self._this_desk_names
        names = {}
        try:
            for app_id, name, _wm_class in self._this_desk_backend().apps():
                names[app_id] = name
        except Exception:
            return {}
        self._this_desk_names = names
        return names

    def this_desk_assignment_labels(self):
        """Zone name -> localized saved app for the canvas workspace and monitor.

        Only slots already read by ``_this_desk_sync`` count, and only where the
        draft canvas still has that zone name: no X11 call and no labels from
        another desk or output.
        """
        monitor = self.current_monitor
        if monitor is None or not self.this_desk_slots:
            return {}
        zone_names = {zone.name for zone in self.zones}
        if not zone_names:
            return {}
        wanted = monitor.casefold()
        slots = [
            slot for slot in self.this_desk_slots
            if slot.output.casefold() == wanted and slot.zone in zone_names
        ]
        if not slots:
            return {}
        names = self._this_desk_app_names()
        return {slot.zone: names.get(slot.app, slot.app) for slot in slots}

    def _this_desk_preview_toggled(self, button):
        if self._this_desk_resetting:
            return
        if not button.get_active():
            self._this_desk_clear_preview()
            return
        self._this_desk_sync()
        if not self._this_desk_ready():
            self._this_desk_clear_preview()
            return
        # Sync clears a preview that no longer matches the context, which also
        # resets the toggle; restore this click's active state before building.
        if not button.get_active():
            self._this_desk_resetting = True
            try:
                button.set_active(True)
            finally:
                self._this_desk_resetting = False
        self._this_desk_build_preview()

    def _this_desk_build_preview(self):
        """Map the selected monitor's zone names to app labels; no side effects."""
        preview = {}
        workspace = self.this_desk_workspace
        monitor = self.current_monitor
        if workspace is None or not self.this_desk_slots or monitor is None:
            self._this_desk_clear_preview()
            return
        try:
            outputs = self._this_desk_backend().outputs(workspace)
        except Exception as exc:
            self.set_status(_("Preview unavailable: {}").format(exc))
            self._this_desk_clear_preview()
            return
        wanted = monitor.casefold()
        targets = {name.casefold(): zones for name, zones in outputs.items()}
        zones = targets.get(wanted) or {}
        names = self._this_desk_app_names()
        for slot in self.this_desk_slots:
            if slot.output.casefold() != wanted:
                continue
            if slot.zone not in zones:
                continue
            preview[slot.zone] = names.get(slot.app, slot.app)
        if not preview:
            self._this_desk_clear_preview()
            self.set_status(_("This monitor has no zones for this workspace."))
            return
        self.this_desk_preview = preview
        self.repaint_canvases()

    def _this_desk_rebuild(self, *_args):
        """Fill the menu from the current context; bounded list, plain-text rows."""
        self._this_desk_sync()
        for child in list(self.this_desk_rows.get_children()):
            self.this_desk_rows.remove(child)
        workspace = self.this_desk_workspace
        slots = self.this_desk_slots
        if workspace is None:
            self.this_desk_title.set_text(_("Workspace unavailable"))
        else:
            self.this_desk_title.set_text(
                _("Workspace {} · saved apps: {}").format(workspace + 1, len(slots))
            )
        self._this_desk_update_header()

        message = None
        if self.this_desk_recipe_error is not None:
            message = _("Saved apps could not be read: {}").format(
                self.this_desk_recipe_error
            )
        elif workspace is None:
            message = _("Workspace unavailable")
        elif not slots:
            message = _("No saved apps for this workspace.")
        if message is not None:
            self.this_desk_rows.pack_start(self._this_desk_text(message), False, False, 0)
        else:
            self._this_desk_fill_rows(slots)
        self.this_desk_rows.show_all()
        self._this_desk_update_actions()

    @staticmethod
    def _this_desk_text(text):
        label = Gtk.Label(label=text, xalign=0)
        label.set_line_wrap(True)
        label.set_max_width_chars(44)
        label.get_style_context().add_class("dim-label")
        return label

    def _this_desk_fill_rows(self, slots):
        """One zone -> app row per saved slot on every output of this workspace."""
        workspace = self.this_desk_workspace
        try:
            outputs = self._this_desk_backend().outputs(workspace)
        except Exception:
            outputs = {}
        targets = {name.casefold(): zones for name, zones in outputs.items()}
        monitor = (self.current_monitor or "").casefold()
        names = self._this_desk_app_names()
        many_outputs = len({slot.output.casefold() for slot in slots}) > 1
        limit = 40
        for slot in slots[:limit]:
            app = names.get(slot.app, slot.app)
            prefix = f"{slot.output} · " if many_outputs else ""
            text = f"{prefix}{slot.zone} — {app}"
            zones = targets.get(slot.output.casefold()) or {}
            if slot.zone not in zones:
                text += f" ({_('target unavailable')})"
            elif slot.output.casefold() != monitor:
                text += f" ({_('another monitor')})"
            label = Gtk.Label(label=text, xalign=0)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_max_width_chars(44)
            self.this_desk_rows.pack_start(label, False, False, 0)
        if len(slots) > limit:
            more = _("and {} more").format(len(slots) - limit)
            self.this_desk_rows.pack_start(self._this_desk_text(more), False, False, 0)

    def _this_desk_start(self, *_args):
        """Explicit Start of the saved recipe, off the UI thread, with its report."""
        if self.this_desk_running:
            return
        if self.edit_workspace is not None:
            self.set_status(_("Switch to this workspace before starting it."))
            return
        self._this_desk_sync()
        workspace = self.this_desk_workspace
        if not self._this_desk_ready() or workspace is None:
            return
        backend = self._this_desk_backend()
        try:
            still_active = backend.current() == workspace
        except Exception:
            still_active = False
        if not still_active:
            self.set_status(_("Switch to this workspace before starting it."))
            return
        self.this_desk_pop.popdown()
        self.this_desk_running = True
        self._this_desk_update_actions()
        self.set_status(_("Starting the saved apps…"))

        def done(statuses, error):
            if not self.get_visible():
                return False
            self.this_desk_running = False
            self._this_desk_update_actions()
            self.set_status(self._this_desk_result(statuses, error))
            return False

        try:
            backend.start(workspace, done)
        except Exception as exc:
            self.this_desk_running = False
            self._this_desk_update_actions()
            self.set_status(_("Start failed: {}").format(exc))

    @staticmethod
    def _this_desk_result(statuses, error):
        if error:
            return _("Start failed: {}").format(error)
        from zone_workspace_start import result_counts

        values = list(statuses) if isinstance(statuses, (list, tuple)) else []
        try:
            placed, kept, attention = result_counts(values)
        except Exception:
            placed = kept = attention = 0
        if attention:
            return _("Start: {} opened, {} already open, {} need attention").format(
                placed, kept, attention
            )
        return _("Start: {} opened, {} already open").format(placed, kept)

    def build_layouts_menu(self):
        """Give templates, saved profiles and the gallery one entry point."""
        self.layouts_btn = Gtk.MenuButton()
        self.layouts_btn.get_style_context().add_class("layouts-toggle")
        self.layouts_btn.set_label(_("Layouts"))
        self.layouts_btn.set_tooltip_text(_("Templates, profiles and gallery"))
        self.layouts_pop = Gtk.Popover()
        self.layouts_book = Gtk.Notebook()
        self.layouts_book.get_style_context().add_class("layouts-book")
        self.layouts_book.set_border_width(6)
        self.layouts_pop.add(self.layouts_book)
        self.layouts_btn.set_popover(self.layouts_pop)

        # Keep the illustrations from the old template chooser, not just its labels.
        tpl_grid = Gtk.Grid(row_spacing=4, column_spacing=4)
        tpl_grid.set_border_width(6)
        tpl_grid.set_column_homogeneous(True)
        for index, (name, zones) in enumerate(templates().items()):
            tpl_grid.attach(
                self._tile(name, zones, lambda n=name, t=zones: self.apply_template(t, n)),
                index % 3, index // 3, 1, 1,
            )
        self.layouts_book.append_page(tpl_grid, Gtk.Label(label=_("Templates")))

        self.prof_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.prof_box.set_border_width(6)
        profiles = Gtk.ScrolledWindow()
        profiles.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        profiles.set_min_content_width(344)
        profiles.set_min_content_height(160)
        profiles.set_max_content_height(372)
        profiles.add(self.prof_box)
        self.layouts_book.append_page(profiles, Gtk.Label(label=_("Profiles")))
        # A long profile list should not make Templates an oversized popover.
        self.layouts_book.connect(
            "switch-page",
            lambda _book, _page, index: profiles.set_propagate_natural_height(index == 1),
        )

        gallery = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        gallery.set_border_width(10)
        hint = Gtk.Label(
            label=_("Browse ready-made layouts and add one to your profiles."),
            xalign=0,
        )
        hint.set_line_wrap(True)
        hint.set_max_width_chars(42)
        hint.get_style_context().add_class("dim-label")
        gallery.pack_start(hint, False, False, 0)
        self.gallery_btn = Gtk.Button(label=_("Layout gallery"))
        self.gallery_btn.set_halign(Gtk.Align.START)
        self.gallery_btn.connect(
            "clicked", lambda _button: self._from_popover(self.layouts_pop, self.gallery_dialog)
        )
        gallery.pack_start(self.gallery_btn, False, False, 0)
        self.layouts_book.append_page(gallery, Gtk.Label(label=_("Gallery")))

        # Reopen against current files; profiles can have been created or removed
        # by the editor or another process since the last visit.
        self.layouts_pop.connect("show", lambda _popover: self.rebuild_profiles_menu())
        self.layouts_book.show_all()
        return self.layouts_btn

    def build_desktop_menu(self):
        """Keep passive viewing and editing distinct."""
        self.desktop_btn = Gtk.MenuButton()
        self.desktop_btn.set_label(_("Desktop"))
        self.desktop_btn.get_style_context().add_class("layouts-toggle")
        self.desktop_pop = Gtk.Popover()
        self.desktop_btn.set_popover(self.desktop_pop)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_border_width(6)

        def item(label, callback):
            row = self._menu_item(
                label, lambda: self._from_popover(self.desktop_pop, callback),
            )
            box.pack_start(row, False, False, 0)
            return row

        self.desktop_grid_item = item(_("Show the saved desktop grid"), self.on_show_grid)
        self.desktop_grid_item.set_tooltip_text(
            _("Shows the saved grid on the active desktop, not the canvas workspace")
        )
        self.desktop_edit_item = item(_("Edit the draft on the desktop"), self.on_edit_desktop)
        item(_("Workspace startup…"), self.on_workspace_start)
        self.desktop_pop.add(box)
        box.show_all()
        return self.desktop_btn

    def on_workspace_start(self, *_unused):
        from zone_workspace_start_live import Backend
        from zone_workspace_start_ui import show

        backend = Backend(self.conf_path)
        count = desktops_count()
        current = backend.current()
        if not count or current is None:
            dialog = Gtk.MessageDialog(
                transient_for=self, modal=True, buttons=Gtk.ButtonsType.CLOSE,
                message_type=Gtk.MessageType.WARNING,
                text=_("Workspace startup needs an active X11 workspace."),
            )
            dialog.run()
            dialog.destroy()
            return
        show(self, backend, count, current, initial_workspace=self.edit_workspace)
        # The dialog saves only on explicit Save; re-read so new assignments
        # enable Preview without waiting for another sync.
        self._this_desk_sync()

    def build_more_menu(self):
        """Everything off the common path, grouped by what it does, the destructive item apart."""
        self.more_btn = Gtk.MenuButton()
        self.more_btn.set_label("⋯")
        self.more_btn.set_tooltip_text(
            _("More: theme, placement, shortcuts, clear")
        )
        self.more_pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_border_width(6)
        self.more_pop.add(box)
        self.more_btn.set_popover(self.more_pop)

        def item(label, callback, style_class=None, icon=None):
            """One row of the menu; the popover closes before the callback runs."""
            row = self._menu_item(
                label,
                lambda f=callback: self._run_from_menu(f),
                style_class,
                icon,
            )
            box.pack_start(row, False, False, 0)
            return row

        def heading(text):
            label = Gtk.Label(label=text, xalign=0)
            label.get_style_context().add_class("dim-label")
            label.set_margin_top(6)
            label.set_margin_start(8)
            box.pack_start(label, False, False, 0)

        heading(_("Theme"))
        item(_("From the wallpaper…"), self.on_theme_from_wallpaper)
        item(_("Window controls…"), self.on_theme_controls)
        item(_("Reload theme.conf"), self.on_theme_reload)
        box.pack_start(Gtk.Separator(), False, False, 4)
        heading(_("Placement"))
        self.target_item = item(
            _("Place the window on another monitor…"), self.open_target_menu
        )
        self.test_item = item(
            _("Place the active window into the selected zone"), self.on_test
        )
        heading(_("Shortcuts"))
        self.hotkeys_item = item(_("Apply hotkeys in Cinnamon"), self.on_hotkeys)
        item(_("Overview of saved shortcuts…"), self.show_shortcuts_overview)
        # The one irreversible row: its own gap and a warning icon, never under the pointer
        # that was aiming at the last harmless item.
        gap = Gtk.Separator()
        gap.set_margin_top(8)
        box.pack_start(gap, False, False, 0)
        item(
            _("Clear all…"),
            self.on_clear_confirmed,
            "destructive-action",
            icon="dialog-warning-symbolic",
        )

        self.target_pop = Gtk.Popover()
        self.target_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.target_box.set_border_width(6)
        self.target_pop.add(self.target_box)

        box.show_all()
        return self.more_btn

    def _run_from_menu(self, callback):
        self.more_pop.popdown()
        callback()

    def build_shortcuts_overview(self):
        """The read-only overview of the **saved** shortcut plan: `(dialog, view)`.

        The data comes from :func:`setup-hotkeys.planned` and the file, not from
        the canvas draft; nothing is installed, saved or reset here. ``None``
        instead of the pair when the saved plan cannot be read.
        """
        try:
            module = _setup_hotkeys_module()
            items = module.planned(self.conf_path)
            entries, duplicates, conflicts = shortcut_overview(
                items, module=module
            )
        except (ImportError, SystemExit, OSError, ValueError) as exc:
            self.set_status(_("shortcut overview not read: {}").format(exc))
            return None

        dlg = Gtk.Dialog(
            title=_("Shortcuts — saved configuration"),
            transient_for=self,
            modal=True,
        )
        dlg.add_button(_("Close"), Gtk.ResponseType.CLOSE)
        dlg.set_default_response(Gtk.ResponseType.CLOSE)
        dlg.set_default_size(560, 420)
        view = Gtk.TextView()
        view.set_editable(False)
        view.set_can_focus(True)
        view.set_cursor_visible(True)
        view.set_monospace(True)
        view.set_wrap_mode(Gtk.WrapMode.WORD)
        view.set_left_margin(8)
        view.set_right_margin(8)
        view.set_top_margin(6)
        view.set_bottom_margin(6)
        view.get_accessible().set_name(_("Shortcuts — saved configuration"))
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_shadow_type(Gtk.ShadowType.IN)
        scroller.set_border_width(6)
        scroller.set_min_content_height(240)
        scroller.set_vexpand(True)
        scroller.add(view)
        dlg.get_content_area().add(scroller)
        self._fill_shortcuts_overview(
            view.get_buffer(), entries, duplicates, conflicts
        )

        def on_key(_widget, event):
            # Escape closes from the keyboard; the arrows/PageUp/PageDown/Home/End
            # are the text view's own, so the overview is readable without a mouse.
            if event.keyval == Gdk.KEY_Escape:
                dlg.response(Gtk.ResponseType.CLOSE)
                return True
            return False

        view.connect("key-press-event", on_key)
        return dlg, view

    def show_shortcuts_overview(self):
        built = self.build_shortcuts_overview()
        if built is None:
            return
        dlg, view = built
        dlg.show_all()
        view.grab_focus()
        dlg.run()
        dlg.destroy()

    def _fill_shortcuts_overview(self, buffer, entries, duplicates, conflicts):
        """The compact text of the overview: names and bindings only, never commands."""
        buffer.create_tag(
            "heading", weight=int(Pango.Weight.BOLD), pixels_above_lines=10
        )
        buffer.create_tag("dim", style=int(Pango.Style.ITALIC))

        def line(text, tag=None):
            end = buffer.get_end_iter()
            if tag:
                buffer.insert_with_tags_by_name(end, text + "\n", tag)
            else:
                buffer.insert(end, text + "\n")

        line(
            _(
                "Saved configuration: this overview describes what setup-hotkeys would register from the saved zones.conf. Unsaved changes on the canvas are not included."
            )
        )
        line("")
        line(
            _("Actions and bindings from the saved file ({count})").format(
                count=len(entries)
            ),
            "heading",
        )
        if entries:
            shown = [(shortcut_text(binding) or binding, name) for name, binding in entries]
            width = min(max((len(label) for label, _name in shown), default=10), 28)
            for label, name in shown:
                line(f"{label:<{width}}  {name}")
        else:
            line(
                _("Nothing would be registered: the saved file has no key bindings."),
                "dim",
            )
        line("")
        line(
            _("Duplicate GridSnap shortcuts ({count})").format(
                count=len(duplicates)
            ),
            "heading",
        )
        if duplicates:
            for binding, names in duplicates:
                label = shortcut_text(binding) or binding
                line(f"{label}  →  {', '.join(names)}")
        else:
            line(_("No duplicate GridSnap shortcuts."), "dim")
        line("")
        line(
            _("Muffin native move conflicts ({count})").format(
                count=len(conflicts or [])
            ),
            "heading",
        )
        if conflicts is None:
            line(
                _(
                    "Muffin's native move bindings could not be read; conflicts were not checked."
                ),
                "dim",
            )
        elif conflicts:
            for direction, binding in conflicts:
                label = shortcut_text(binding) or binding
                line(f"{label}  →  move {direction}")
        else:
            line(_("No conflicts with Muffin's native move shortcuts."), "dim")
        line("")
        line(
            _(
                "Only duplicate GridSnap shortcuts and Muffin's native move shortcuts (push-tile-left/right/up/down) are compared. This is not an exhaustive conflict report; the commands themselves are not shown."
            ),
            "dim",
        )

    def open_target_menu(self):
        """The second-level "on another monitor" choice: monitor → the zones of its set."""
        self.rebuild_target_menu()
        self.target_pop.set_relative_to(self.more_btn)
        self.target_pop.show_all()
        self.target_pop.popup()

    def on_clear_confirmed(self):
        dlg = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.YES_NO,
            text=_("Clear all zones?"),
        )
        dlg.format_secondary_text(
            _("The set on the canvas becomes empty until you save another layout.")
        )
        answer = dlg.run()
        dlg.destroy()
        if answer == Gtk.ResponseType.YES:
            self.on_clear()

    def build_sidebar(self):
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        side.set_size_request(300, -1)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        label = Gtk.Label(label=_("Zones"), xalign=0)
        label.get_style_context().add_class("sidebar-heading")
        head.pack_start(label, False, False, 0)
        head.pack_start(Gtk.Box(), True, True, 0)
        add = Gtk.Button()
        add.set_image(Gtk.Image.new_from_icon_name("list-add-symbolic", Gtk.IconSize.BUTTON))
        add.set_tooltip_text(_("Add zone"))
        add.get_style_context().add_class("flat")
        add.connect("clicked", lambda _b: self.on_add())
        head.pack_end(add, False, False, 0)
        side.pack_start(head, False, False, 0)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(200)
        self.listbox = Gtk.ListBox()
        self.listbox.get_style_context().add_class("zone-list")
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-selected", self.on_row_selected)
        scroller.add(self.listbox)
        side.pack_start(scroller, True, True, 0)

        self.inspector = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        heading = Gtk.Label(label=_("Selected zone"), xalign=0)
        heading.get_style_context().add_class("sidebar-heading")
        self.inspector.pack_start(heading, False, False, 0)
        grid = Gtk.Grid(row_spacing=8, column_spacing=8)
        grid.attach(Gtk.Label(label=_("Name"), xalign=0), 0, 0, 1, 1)
        self.name_entry = Gtk.Entry()
        self.name_entry.connect("changed", self.on_name_changed)
        grid.attach(self.name_entry, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label=_("Shortcut"), xalign=0), 0, 1, 1, 1)
        shortcut_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.record_shortcut_btn = Gtk.Button(label=_("Record shortcut…"))
        self.record_shortcut_btn.get_style_context().add_class("zone-shortcut")
        self.record_shortcut_btn.set_tooltip_text(_("Record shortcut…"))
        self.record_shortcut_btn.connect("clicked", self.on_record_shortcut)
        shortcut_box.pack_start(self.record_shortcut_btn, False, False, 0)
        self.clear_shortcut_btn = Gtk.Button.new_from_icon_name(
            "edit-clear-symbolic", Gtk.IconSize.BUTTON,
        )
        self.clear_shortcut_btn.get_style_context().add_class("flat")
        self.clear_shortcut_btn.set_tooltip_text(_("Remove shortcut"))
        self.clear_shortcut_btn.get_accessible().set_name(_("Remove shortcut"))
        self.clear_shortcut_btn.connect("clicked", lambda _button: self.apply_shortcut(""))
        shortcut_box.pack_start(self.clear_shortcut_btn, False, False, 0)
        grid.attach(shortcut_box, 1, 1, 1, 1)
        self.geom_label = Gtk.Label(xalign=0)
        self.geom_label.get_style_context().add_class("dim-label")
        self.geom_label.set_line_wrap(True)
        grid.attach(self.geom_label, 0, 2, 2, 1)
        self.inspector.pack_start(grid, False, False, 0)
        side.pack_start(self.inspector, False, False, 0)

        self.empty_hint = Gtk.Label(
            label=_("Select a zone in the list to edit it, or double-click the canvas to add one."),
            xalign=0,
        )
        self.empty_hint.set_line_wrap(True)
        self.empty_hint.get_style_context().add_class("dim-label")
        # `show_all()` runs after construction and would show it unconditionally; visibility here
        # follows the selection (refresh_panel), not the tree walk.
        self.empty_hint.set_no_show_all(True)
        side.pack_start(self.empty_hint, False, False, 0)
        return side

    def build_status_bar(self):
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.get_style_context().add_class("status-bar")
        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class("dim-label")
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        bar.pack_start(self.status, True, True, 0)
        # The saved grid keeps its own label: transient status messages must not replace it.
        # It names the source and the profile the desktop grid would load for this output
        # and workspace, not the draft on the canvas.
        self.saved_layout_label = Gtk.Label(xalign=1)
        self.saved_layout_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.saved_layout_label.set_max_width_chars(60)
        bar.pack_start(self.saved_layout_label, False, False, 0)
        # Shown only while the canvas holds unsaved edits; never for the saved grid itself.
        self.draft_label = Gtk.Label(xalign=1, label=_("unsaved changes"))
        self.draft_label.set_margin_start(5)
        self.draft_label.set_tooltip_text(
            _("The canvas has edits that are not saved yet; the saved grid is unchanged.")
        )
        self.draft_label.set_no_show_all(True)
        bar.pack_start(self.draft_label, False, False, 0)
        return bar


    # ---- state

    def workarea(self):
        """The work area of the current monitor; for a disconnected one — the first on screen."""
        if not self.combo_entries:
            return self.fallback_area
        _name, rect = self.combo_entries[self.monitor_index]
        return rect or self.fallback_area

    def set_status(self, text):
        """A message on one line; the status always shows whose set is on the canvas."""
        self.message = text
        self.update_status()

    def update_status(self):
        """One line: the last event, or whose set is on the canvas.

        The saved grid and the draft marker sit beside it as separate labels, so a transient
        message never hides which saved layout the desktop grid would load, nor that the
        canvas holds unsaved edits.
        """
        if getattr(self, "status", None) is None:
            return
        self.status.set_text(self.message or self.set_hint())
        self.update_layout_labels()
        chip = getattr(self, "mon_combo", None)
        if chip is not None:
            chip.set_tooltip_text(
                getattr(self, "saved_layout_tooltip", "")
                or _("The monitor whose set is on the canvas")
            )

    def _layout_output(self):
        """The output the saved-grid line describes — the selected one, or the first before show_monitor."""
        if self.current_monitor is not None:
            return self.current_monitor
        return self.combo_entries[0][0] if self.combo_entries else ""

    def update_layout_labels(self):
        """Render the saved grid and the draft marker from the cached description."""
        saved = getattr(self, "saved_layout_label", None)
        if saved is None:
            return
        note = getattr(self, "workspace_note", None)
        if not isinstance(note, dict):
            note = {}
        source = note.get("source", "unavailable")
        profile = note.get("profile")
        missing = tuple(note.get("missing") or ())
        output = self._layout_output()
        active = any(name == output and rect is not None for name, rect in self.combo_entries)
        if self.combo_entries and not active:
            # An inactive output does not have an applied grid. Put this fact first;
            # a suffix could be lost if the label is ellipsized.
            text = _("saved grid: monitor not connected")
            missing = ()
        elif source == "monitor":
            text = _("saved grid: monitor {output} · profile \"{profile}\"").format(
                output=output, profile=profile or _("unknown")
            )
        elif source == "workspace":
            text = _("saved grid: workspace profile \"{}\"").format(profile or _("unknown"))
        elif source == "default":
            text = _("saved grid: default set")
        else:
            text = _("saved grid: unavailable")
        if missing:
            text += _(" · profiles missing: {}").format(
                ", ".join(f"\"{name}\"" for name in missing)
            )
        tooltip = text + "\n" + _(
            "This is the saved grid for the selected output and workspace, not the canvas draft."
        )
        if source == "unavailable":
            tooltip += "\n" + _("The saved layout could not be read; the canvas is still editable.")
        elif missing:
            tooltip += "\n" + _("A missing profile falls back to the next saved source.")
        if self.combo_entries and not active:
            tooltip += "\n" + _(
                "The selected monitor is not connected: no desktop grid is drawn for it."
            )
        saved.set_text(text)
        saved.set_tooltip_text(tooltip)
        self.saved_layout_tooltip = tooltip
        draft = getattr(self, "draft_label", None)
        if draft is not None:
            draft.set_visible(bool(self.dirty))

    # ---- theme

    THEME_FILE_KEY = "theme-file"

    def _editor_theme_choice(self):
        """The explicitly saved palette id, or None for the file palette."""
        read = getattr(zone_theme, "editor_theme_choice", None)
        if read is None:
            return None
        try:
            return read(self.conf_path)
        except (OSError, ValueError, SystemExit):
            return None

    def _load_editor_theme(self):
        """The selected palette when the theme API provides one, else theme.conf."""
        load = getattr(zone_theme, "load_editor_theme", None)
        if load is None:
            return zone_theme.load(self.conf_path)
        try:
            selected = load(self.conf_path)
        except (OSError, ValueError, SystemExit):
            return zone_theme.load(self.conf_path)
        return selected if selected is not None else zone_theme.load(self.conf_path)

    def build_theme_chooser(self):
        """One compact palette chooser: the named presets plus the file's own palette."""
        presets = getattr(zone_theme, "EDITOR_PRESETS", None)
        if not isinstance(presets, Mapping):
            presets = {}
        self.theme_combo = Gtk.ComboBoxText()
        self.theme_combo.append(self.THEME_FILE_KEY, _("Theme from file"))
        for key, name in presets.items():
            if key == self.THEME_FILE_KEY:
                continue
            self.theme_combo.append(str(key), str(name))
        for cell in self.theme_combo.get_cells():
            # A long preset name must not widen the header past the window.
            cell.set_property("max-width-chars", 18)
            cell.set_property("ellipsize", Pango.EllipsizeMode.END)
        choice = self._editor_theme_choice()
        if choice not in presets:
            choice = self.THEME_FILE_KEY
        self.theme_combo.set_tooltip_text(
            _("The editor palette; a named palette is saved as the editor choice")
        )
        self._theme_loading = True
        self.theme_combo.set_active_id(choice)
        self._theme_loading = False
        self.theme_combo.connect("changed", self.on_theme_choice)
        return self.theme_combo

    def on_theme_choice(self, combo):
        """Persist a person's palette choice and repaint at once; never touch controls."""
        if getattr(self, "_theme_loading", False):
            return
        key = combo.get_active_id()
        if key is None:
            return
        save = getattr(zone_theme, "save_editor_theme_choice", None)
        if save is not None:
            try:
                save(self.conf_path, key)
            except (OSError, ValueError, SystemExit) as exc:
                self._theme_loading = True
                self.theme_combo.set_active_id(
                    self._editor_theme_choice() or self.THEME_FILE_KEY
                )
                self._theme_loading = False
                self.set_status(_("theme choice not saved: {}").format(exc))
                return
        self.reload_theme()
        self.set_status(_("theme: {}").format(combo.get_active_text()))

    def reload_theme(self):
        """Re-read the selected palette and repaint the editor without a restart."""
        self.theme = self._load_editor_theme()
        css = self.theme.gtk_css().encode("utf-8")
        for provider in self._providers:
            provider.load_from_data(css)
        self.repaint_canvases()

    def follow_controls_theme(self):
        """A generated controls theme follows the palette; a hand-written one is never touched.

        The daemon does the same on its poll, but the editor may run without it, and a user who
        just picked **From the wallpaper…** or **Reload theme.conf** expects the files to match
        what is in `theme.conf`.
        """
        try:
            return zone_theme.refresh_gtk_theme(self.conf_path, theme=self.theme)
        except (OSError, ValueError) as exc:
            self.set_status(_("controls theme not refreshed: {}").format(exc))
            return None

    def on_theme_reload(self):
        self.reload_theme()
        self.follow_controls_theme()
        self.set_status(
            _("theme reloaded: {}").format(self.theme.path or _("default palette"))
        )

    def on_theme_from_wallpaper(self):
        image = zone_theme.wallpaper_image()
        if not image:
            self.set_status(_("no wallpaper found in the desktop settings"))
            return
        try:
            theme = zone_theme.from_wallpaper(image)
        except ValueError as exc:
            self.set_status(_("cannot read the wallpaper: {}").format(exc))
            return
        target = zone_theme.theme_path(self.conf_path)
        zone_theme.write_theme(theme, target, source=image)
        self.reload_theme()
        self.follow_controls_theme()
        self.set_status(_("theme written: {}").format(target))

    def on_theme_controls(self):
        directory = os.path.expanduser(zone_theme.GTK_THEME_DIR)
        zone_theme.write_gtk_theme(directory, self.theme)
        self.set_status(
            _("controls theme written: {} (Cinnamon Settings, Themes, Controls)").format(directory)
        )

    def workspace_hint(self):
        """The saved grid for the selected output and the active workspace.

        ``describe_layout_source`` names what the desktop grid would actually load —
        ``[monitors]`` → ``[workspaces]`` → ``zones.conf`` — and the requested profiles
        that are not on disk. The editor edits ``zones.conf`` itself, so this note
        explains why the saved desktop grid can differ from the canvas draft.
        """
        output = self._layout_output()
        try:
            return describe_layout_source(
                self.conf_path, output, zt.current_workspace_or_first()
            )
        except (SystemExit, ValueError, OSError):
            return {"source": "unavailable", "profile": None, "missing": ()}

    def refresh_workspace_hint(self):
        """Recompute the saved-grid note and refresh the status."""
        self.workspace_note = self.workspace_hint()
        self._this_desk_sync()
        # A focus event can arrive before build_ui — then there is no status yet.
        if getattr(self, "status", None) is not None:
            self.update_status()

    def set_hint(self):
        """Its own set, inheritance or the shared `[zones]` — by the current monitor."""
        name = self.current_monitor
        if name is None:
            return _("no set selected")
        rect = dict(self.combo_entries).get(name)
        return geom.set_origin_text(
            name,
            self._is_own(name),
            shared=(name == self.default_monitor),
            offline=rect is None,
        )

    def _is_own(self, monitor):
        """Whether the monitor has a set of its own: a section in the file or edits in the editor."""
        return monitor in self.file_own or monitor in self.edited

    def set_dirty(self, val):
        self.dirty = val
        if val:
            self.profile_source = None
            # Any edit cancels the previous "saved…" in the status.
            self.message = ""
        if val and self.current_monitor is not None and self.current_monitor != self.default_monitor:
            # An edit of an inherited set makes it its own: on saving, the
            # monitor gets a section of its own, [zones:<output>].
            self.edited.add(self.current_monitor)
        self.set_title(("● " if val else "") + _("Gridsnap - window grid"))
        save = getattr(self, "save_btn", None)
        if save is not None:
            save.set_sensitive(val)
        self.update_status()

    def show_monitor(self, name):
        """Show the set of the monitor: the section from the file or a copy of the shared `[zones]`."""
        if name != self.current_monitor:
            self._this_desk_clear_preview()
            self.close_desktop_edit()
        if getattr(self.canvas, "drag", None) is not None:
            self.canvas.end_drag()
        index = next(
            (i for i, (item, _rect) in enumerate(self.combo_entries) if item == name), 0
        )
        if name == self.default_monitor:
            self.zones = self.default_zones
        elif name in self.sets:
            self.zones = self.sets[name]
        else:
            zones, _own = geom.set_for_monitor(name, self.sets, self.default_zones)
            self.zones = self.sets[name] = zones
        self.current_monitor = name
        self.profile_source = None
        self.monitor_index = index
        self.selected = 0 if self.zones else None
        self.message = ""
        self._loading = True
        self.mon_combo.set_active(index)
        self._loading = False
        self._this_desk_clear_preview()
        self.refresh_panel()
        self.refresh_workspace_hint()
        if self.edit_workspace is not None and name.casefold() in self.workspace_monitor_overrides:
            self.set_status(_("{} keeps its own zones on workspace {}.").format(
                name, self.edit_workspace + 1
            ))
        self.repaint_canvases()

    def set_zones(self, zones):
        """Replace the contents in place and forget gestures from that version."""
        self.drag_history.clear(self.zones)
        self.zones[:] = list(zones)
        self._sync_quick_undo()

    def _sync_quick_undo(self):
        """The header undo button: a valid frame for this draft, and no gesture running."""
        button = getattr(self, "quick_undo_btn", None)
        if button is None:
            return
        canvas = getattr(self, "canvas", None)
        desktop_canvas = getattr(self, "desktop_canvas", None)
        gesture = (canvas is not None and canvas.drag is not None) or (
            desktop_canvas is not None and desktop_canvas.drag is not None
        )
        button.set_sensitive(not gesture and self.drag_history.can_undo(self.zones))

    def undo_drag(self):
        """Undo one finished move or resize in the current draft, without saving."""
        if self.canvas.drag is not None or (
            self.desktop_canvas is not None and self.desktop_canvas.drag is not None
        ):
            return False
        change = self.drag_history.undo(self.zones)
        if change is None:
            return False
        zone, before = change
        zone.x, zone.y, zone.w, zone.h = before
        self.selected = next(i for i, item in enumerate(self.zones) if item is zone)
        self.refresh_panel()
        self.set_dirty(True)
        self.set_status(_("Undid the last zone drag"))
        self.repaint_canvases()
        return True

    def select_monitor_index(self, index):
        """Show the monitor by its number in the combo — the ``--monitor`` argument."""
        if index is None or not 0 <= index < len(self.combo_entries):
            return
        self.show_monitor(self.combo_entries[index][0])

    def _draft(self, monitor):
        """The draft of a monitor's set: the shown one, the one from the file or a copy of the shared set."""
        if monitor == self.default_monitor:
            return self.default_zones
        if monitor in self.sets:
            return self.sets[monitor]
        return [z.copy() for z in self.default_zones]

    def _all_drafts(self):
        """The sets of all monitors — both on screen and disconnected (their sections live on)."""
        return {name: self._draft(name) for name, _rect in self.combo_entries}

    def _all_zone_names(self):
        """The zone names of all sets — the targets of the `[rules]` rules are checked against them."""
        names = set()
        for zones in self._all_drafts().values():
            names.update(z.name for z in zones)
        return names

    def select(self, index):
        self.selected = index
        self._loading = True
        self.listbox.unselect_all()
        if index is not None and index < len(self.zones):
            row = self.listbox.get_row_at_index(index)
            if row is not None:
                self.listbox.select_row(row)
        self._loading = False
        self.refresh_panel()
        self.repaint_canvases()

    def refresh_panel(self):
        self._loading = True
        for row in self.listbox.get_children():
            self.listbox.remove(row)
        for i, z in enumerate(self.zones):
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            box.set_border_width(2)
            # The zone colour is identity here (and in the picker); the canvas stays neutral.
            swatch = Gtk.DrawingArea()
            swatch.set_size_request(10, 10)
            swatch.set_valign(Gtk.Align.CENTER)
            col = self.theme.zone_rgb(i)
            swatch.connect("draw", self._draw_swatch, col)
            name = Gtk.Label(label=z.name, xalign=0)
            key = Gtk.Label(label=shortcut_text(z.binding), xalign=1)
            key.set_ellipsize(Pango.EllipsizeMode.END)
            key.get_style_context().add_class("zone-shortcut")
            box.pack_start(swatch, False, False, 0)
            box.pack_start(name, True, True, 0)
            box.pack_end(key, False, False, 0)
            row.add(box)
            row.show_all()
            self.listbox.add(row)
        if self.selected is not None and self.selected < len(self.zones):
            row = self.listbox.get_row_at_index(self.selected)
            if row:
                self.listbox.select_row(row)
            z = self.zones[self.selected]
            self.name_entry.set_text(z.name)
            self.name_entry.set_sensitive(True)
            shortcut = shortcut_text(z.binding)
            self.record_shortcut_btn.set_label(shortcut or _("Record shortcut…"))
            accessible = _("Record shortcut…")
            if shortcut:
                accessible += " " + shortcut
            self.record_shortcut_btn.get_accessible().set_name(accessible)
            self.record_shortcut_btn.set_sensitive(True)
            self.clear_shortcut_btn.set_sensitive(bool(z.binding))
            self.update_geom_label()
        else:
            self.name_entry.set_text("")
            self.name_entry.set_sensitive(False)
            self.record_shortcut_btn.set_label(_("Record shortcut…"))
            self.record_shortcut_btn.set_sensitive(False)
            self.clear_shortcut_btn.set_sensitive(False)
            self.geom_label.set_text("—")
        inspector = getattr(self, "inspector", None)
        if inspector is not None:
            inspector.set_visible(self.selected is not None)
        hint = getattr(self, "empty_hint", None)
        if hint is not None:
            hint.set_visible(self.selected is None)
        self._loading = False

    def update_geom_label(self):
        if self.selected is None or self.selected >= len(self.zones):
            self.geom_label.set_text("—")
            return
        z = self.zones[self.selected]
        _x, _y, ww, wh = self.workarea()
        self.geom_label.set_text(
            _("{} % × {} % · {} × {} px").format(
                round(z.w * 100),
                round(z.h * 100),
                round(ww * z.w),
                round(wh * z.h),
            )
        )

    @staticmethod
    def _draw_swatch(widget, cr, col):
        a = widget.get_allocation()
        rounded_path(cr, 1, 1, a.width - 2, a.height - 2, 3)
        cr.set_source_rgb(*col)
        cr.fill()

    # ---- panel handlers

    def on_row_selected(self, _lb, row):
        if self._loading or row is None:
            return
        self.selected = row.get_index()
        self.refresh_panel()
        self.repaint_canvases()

    def on_name_changed(self, entry):
        if self._loading or self.selected is None:
            return
        z = self.zones[self.selected]
        new = sanitize_name(entry.get_text())
        if not new or any(o.name == new for o in self.zones if o is not z):
            return
        z.name = new
        self.set_dirty(True)
        self.refresh_panel()
        self.repaint_canvases()

    def _shortcut_drafts(self):
        """Every draft, including the shared default set when no monitor shows it."""
        drafts = list(self._all_drafts().values())
        if not any(zones is self.default_zones for zones in drafts):
            drafts.append(self.default_zones)
        if not any(zones is self.zones for zones in drafts):
            drafts.append(self.zones)
        return drafts

    def _shortcut_conflict(self, value, zone_name):
        """The name of a different zone already using this shortcut, or ``None``."""
        for zones in self._shortcut_drafts():
            for other in zones:
                if other.name == zone_name or not other.binding:
                    continue
                if normalize_shortcut(other.binding) == value:
                    return other.name
        return None

    def _shortcut_copies(self, zone_name):
        """All zone objects with this name: one name is one key in `[keys]`."""
        copies = []
        seen = set()
        for zones in self._shortcut_drafts():
            for zone in zones:
                if zone.name == zone_name and id(zone) not in seen:
                    seen.add(id(zone))
                    copies.append(zone)
        return copies

    def apply_shortcut(self, binding):
        """Set the selected zone's shortcut in the draft only.

        ``False`` for an invalid binding or one another zone already uses. An
        empty string is explicit clearing. Nothing is written to disk here.
        """
        if self.selected is None or not 0 <= self.selected < len(self.zones):
            return False
        zone = self.zones[self.selected]
        if not isinstance(binding, str):
            return False
        value = ""
        if binding.strip():
            value = normalize_shortcut(binding)
            if value is None:
                return False
            if self._shortcut_conflict(value, zone.name) is not None:
                return False
        copies = self._shortcut_copies(zone.name)
        if not any(other is zone for other in copies):
            copies.append(zone)
        for other in copies:
            other.binding = value
        self.set_dirty(True)
        self.refresh_panel()
        self.repaint_canvases()
        return True

    def on_record_shortcut(self, *_unused):
        """Open the modal shortcut capture dialog for the selected zone."""
        if self.selected is None or not 0 <= self.selected < len(self.zones):
            self.set_status(_("choose a zone"))
            return
        zone = self.zones[self.selected]
        dialog = Gtk.Dialog(title=_("Record shortcut"), transient_for=self, modal=True)
        dialog.set_resizable(False)
        dialog.set_default_size(380, -1)
        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_border_width(12)

        description = Gtk.Label(label=_("Move the active window to the named zone"), xalign=0)
        description.set_line_wrap(True)
        content.pack_start(description, False, False, 0)
        zone_label = Gtk.Label(label=zone.name, xalign=0)
        zone_label.get_style_context().add_class("dim-label")
        content.pack_start(zone_label, False, False, 0)
        info = Gtk.Label(
            label=_(
                "Press the shortcut keys now. Ctrl, Alt or Super plus another key is required; Shift may be added. Cinnamon shortcuts take Ctrl, Alt or Super plus a letter or digit, with exactly one non-modifier key."
            ),
            xalign=0,
        )
        info.set_line_wrap(True)
        info.set_max_width_chars(42)
        content.pack_start(info, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.pack_start(Gtk.Label(label=_("Shortcut"), xalign=0), False, False, 0)
        candidate = Gtk.Label(label="—", xalign=0)
        candidate.get_style_context().add_class("zone-shortcut")
        row.pack_start(candidate, True, True, 0)
        content.pack_start(row, False, False, 0)

        conflict = Gtk.Label(xalign=0)
        conflict.get_style_context().add_class("shortcut-conflict")
        conflict.set_line_wrap(True)
        conflict.set_max_width_chars(42)
        content.pack_start(conflict, False, False, 0)

        dialog.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        confirm = dialog.add_button(_("Confirm"), Gtk.ResponseType.OK)
        confirm.get_style_context().add_class("suggested-action")
        confirm.get_style_context().add_class("shortcut-confirm")
        confirm.set_can_default(True)
        confirm.set_sensitive(False)
        dialog.set_default_response(Gtk.ResponseType.OK)
        chosen = {"value": ""}

        def on_capture_key(_dialog, event):
            if event.keyval == Gdk.KEY_Escape:
                dialog.response(Gtk.ResponseType.CANCEL)
                return True
            if event.keyval in _MODIFIER_KEYVALS:
                return True
            mods = _canonical_mods(event.state)
            if not int(mods) & int(_SHORTCUT_REQUIRED):
                if event.keyval in (
                    Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Return, Gdk.KEY_KP_Enter,
                ):
                    # Let GTK move focus and activate the selected/default button.
                    return False
                if event.keyval == Gdk.KEY_space and isinstance(dialog.get_focus(), Gtk.Button):
                    return False
            value = _shortcut_from_key(event.keyval, mods)
            if value is None:
                try:
                    attempt = Gtk.accelerator_name(event.keyval, mods)
                except Exception:
                    attempt = ""
                candidate.set_text(shortcut_text(attempt) if attempt else "—")
                conflict.set_text(_("Use Ctrl, Alt or Super plus another key."))
                confirm.set_sensitive(False)
                chosen["value"] = ""
                return True
            candidate.set_text(shortcut_text(value))
            chosen["value"] = value
            name = self._shortcut_conflict(value, zone.name)
            if name is not None:
                conflict.set_text(
                    _("This shortcut is already used by zone \"{}\".").format(name)
                )
                confirm.set_sensitive(False)
            else:
                conflict.set_text("")
                confirm.set_sensitive(True)
            return True

        dialog.connect("key-press-event", on_capture_key)
        self._capturing = True
        try:
            dialog.show_all()
            answer = dialog.run()
        finally:
            self._capturing = False
            dialog.destroy()
        value = chosen["value"]
        if answer == Gtk.ResponseType.OK and value:
            if not self.apply_shortcut(value):
                self.set_status(_("shortcut not applied"))

    def on_monitor_changed(self, combo):
        if self._loading:
            return
        index = combo.get_active()
        if not 0 <= index < len(self.combo_entries):
            return
        self.show_monitor(self.combo_entries[index][0])

    def on_key(self, _w, ev):
        if getattr(self, "_capturing", False):
            # The capture dialog owns the keyboard: Ctrl+S must not save.
            return True
        if ev.keyval == Gdk.KEY_z and _canonical_mods(ev.state) == Gdk.ModifierType.CONTROL_MASK:
            if isinstance(self.get_focus(), (Gtk.Editable, Gtk.TextView)):
                return False
            return self.undo_drag()
        if ev.state & Gdk.ModifierType.CONTROL_MASK and ev.keyval == Gdk.KEY_s:
            self.on_save()
            return True
        return False

    def on_focus(self, *_args):
        """The window is focused again — refresh the note about the active workspace."""
        self.refresh_workspace_hint()
        return False

    # ---- actions

    def _unique_name(self, base="zone"):
        return unique_name(self.zones, base)

    def add_zone_at(self, fx, fy):
        w = h = 1 / 3
        x = min(max(0.0, fx - w / 2), 1 - w)
        y = min(max(0.0, fy - h / 2), 1 - h)
        used = {normalize_shortcut(z.binding) or z.binding for z in self.zones}
        n = 1
        while normalize_shortcut(f"<Super><Alt>{n}") in used and n < 10:
            n += 1
        z = Zone(self._unique_name(), x, y, w, h, f"<Super><Alt>{n}" if n < 10 else "")
        self.zones.append(z)
        self.select(len(self.zones) - 1)
        self.set_dirty(True)
        self.repaint_canvases()

    def on_add(self):
        self.add_zone_at(0.5, 0.5)

    def on_remove(self):
        self.remove_selected()

    def remove_selected(self):
        if self.selected is None or not self.zones:
            return
        del self.zones[self.selected]
        self.selected = min(self.selected, len(self.zones) - 1) if self.zones else None
        self.select(self.selected)
        self.set_dirty(True)
        self.repaint_canvases()

    def on_duplicate(self):
        if self.selected is None:
            return
        z = self.zones[self.selected].copy()
        z.name = self._unique_name()
        z.binding = ""
        z.x = min(1 - z.w, z.x + 0.03)
        z.y = min(1 - z.h, z.y + 0.03)
        self.zones.append(z)
        self.select(len(self.zones) - 1)
        self.set_dirty(True)
        self.repaint_canvases()

    def on_clear(self):
        self.set_zones([])
        self.selected = None
        self.select(None)
        self.set_dirty(True)
        self.repaint_canvases()

    def apply_template(self, zones, name):
        self.set_zones([z.copy() for z in zones])
        self.selected = 0 if self.zones else None
        self.select(self.selected)
        self.set_dirty(True)
        self.repaint_canvases()
        self.set_status(
            _("template \"{}\": {} zones (don't forget to save)").format(name, len(self.zones))
        )

    # ---- profiles

    def rebuild_profiles_menu(self):
        """Rebuild the "Profiles" menu: the file's own set, the saved profiles, then the actions.

        Every profile row is a picture plus the counts under its name: the geometry is the
        default set of the profile, the counts come from :func:`zone_config.profiles_overview`
        (all sets, the ``[rules]`` pairs and the ``[workspaces]``/``[monitors]`` bindings).
        """
        for child in self.prof_box.get_children():
            self.prof_box.remove(child)
        own = self._own_set_row()
        if own is not None:
            self.prof_box.pack_start(own, False, False, 0)
        for row in profiles_overview(self.conf_path):
            if row["broken"]:
                broken = Gtk.Label(
                    label=_("{} — the file cannot be read").format(row["name"]), xalign=0
                )
                broken.get_style_context().add_class("dim-label")
                broken.set_margin_top(4)
                broken.set_margin_start(8)
                self.prof_box.pack_start(broken, False, False, 0)
                continue
            self.prof_box.pack_start(
                self._layout_row(
                    row["zones"],
                    row["name"],
                    self._profile_meta(row),
                    lambda n=row["name"]: self.load_profile(n),
                    active=row["name"] == self.profile_source,
                ),
                False,
                False,
                0,
            )
        self.prof_box.pack_start(Gtk.Separator(), False, False, 2)

        def action(label, callback):
            """A row that puts the popover away before the dialog it opens comes up."""

            def run():
                self.layouts_pop.popdown()
                callback()

            self.prof_box.pack_start(self._menu_item(label, run), False, False, 0)

        action(_("Workspace profiles…"), self.workspace_profiles_dialog)
        action(_("Monitor profiles…"), self.monitor_profiles_dialog)
        action(_("Save the current layout as a profile…"), self.save_profile_dialog)
        action(_("Delete profile…"), self.remove_profile_dialog)
        self.prof_box.show_all()

    # ---- the gallery of ready-made layouts

    def _gallery_zones(self, gid):
        """The shape a gallery card draws: its default set, or the first non-empty monitor set."""
        try:
            layout = load_gallery_layout(gid)
        except (GalleryError, SystemExit, ValueError, OSError):
            return []
        if layout["zones"]:
            return layout["zones"]
        for zones in layout["monitors"].values():
            if zones:
                return zones
        return []

    def gallery_dialog(self):
        """The "Layout gallery" dialog: a ready-made scenario → a profile → the canvas.

        The list is built from `zone_config.gallery_layouts()` — the title, the
        description and how many zones. A choice **copies** the layout into a profile
        (`install_gallery_layout`) instead of editing the catalog: after that it is edited
        as one's own, and the gallery stays a gallery.
        """
        try:
            layouts = gallery_layouts()
        except (GalleryError, OSError) as exc:
            self.set_status(_("gallery could not be read: {}").format(exc))
            return
        if not layouts:
            self.set_status(_("the gallery has no layouts"))
            return
        dlg = Gtk.Dialog(title=_("Layout gallery"), transient_for=self, modal=True)
        dlg.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        add = dlg.add_button(_("Add to profiles…"), Gtk.ResponseType.OK)
        add.get_style_context().add_class("suggested-action")
        add.set_can_default(True)
        dlg.set_default_response(Gtk.ResponseType.OK)
        box = dlg.get_content_area()
        box.set_border_width(10)
        intro = Gtk.Label(
            label=_(
                "A ready-made layout is zones, hotkeys and application rules. Choosing it creates a profile; from then on you edit the profile as your own."
            ),
            xalign=0,
        )
        intro.set_line_wrap(True)
        intro.set_max_width_chars(64)
        intro.get_style_context().add_class("dim-label")
        box.add(intro)
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        listbox.get_style_context().add_class("gallery-list")
        for item in layouts:
            row = Gtk.ListBoxRow()
            holder = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            holder.set_border_width(6)
            picture = self._gallery_zones(item["id"])
            holder.pack_start(self._thumb(picture, GALLERY_THUMB), False, False, 0)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            head = Gtk.Label(
                label=_("{} — {} zones").format(item["title"], len(item["zones"])),
                xalign=0,
            )
            # The title in bold (Pango directly, without markup): in a list of
            # eight rows you cannot otherwise see where a row ends and the next begins.
            weight = Pango.AttrList()
            weight.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
            head.set_attributes(weight)
            text.pack_start(head, False, False, 0)
            desc = Gtk.Label(label=item["description"], xalign=0)
            desc.set_line_wrap(True)
            desc.set_max_width_chars(54)
            desc.get_style_context().add_class("dim-label")
            text.pack_start(desc, False, False, 0)
            holder.pack_start(text, True, True, 0)
            row.add(holder)
            listbox.add(row)
        listbox.select_row(listbox.get_row_at_index(0))
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_size_request(560, 420)
        scroller.add(listbox)
        box.add(scroller)
        dlg.show_all()
        resp = dlg.run()
        chosen = listbox.get_selected_row()
        # Take the index before destroy: for a detached row it can become -1.
        index = chosen.get_index() if chosen is not None else None
        dlg.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        if index is None or index < 0:
            self.set_status(_("no layout selected"))
            return
        self.install_gallery_dialog(layouts[index])

    def install_gallery_dialog(self, item):
        """Create a profile from a gallery layout and offer to load it."""
        gid = item["id"]
        name = self._ask_text(
            _("Add the layout to profiles"),
            _("Profile name for the layout \"{}\"").format(item["title"]),
            gid,
        )
        if not name:
            return
        safe = sanitize_profile_name(name)
        if not safe:
            self.set_status(_("empty profile name"))
            return
        # The profile already exists — ask instead of overwriting silently: the name could
        # be taken by a layout of one's own, and a choice from the gallery must not wipe it.
        force = os.path.exists(profile_path(safe, self.conf_path))
        if force and not self._ask_yes_no(
            _("Profile \"{}\" already exists. Overwrite it with the layout \"{}\"?").format(
                safe, item["title"]
            )
        ):
            self.set_status(
                _("layout not added: profile \"{}\" already exists").format(safe)
            )
            return
        try:
            path = install_gallery_layout(
                gid, name=safe, conf_path=self.conf_path, force=force
            )
        except (GalleryError, OSError) as exc:
            self.set_status(_("layout not added: {}").format(exc))
            return
        self.set_status(
            _("layout \"{}\" → profile \"{}\": {}").format(item["title"], safe, path)
        )
        if self._ask_yes_no(_("Load the layout \"{}\" into the canvas?").format(item["title"])):
            self.load_profile(safe)

    def _ask_yes_no(self, question):
        """Ask "yes/no" with a modal dialog; ``True`` — "Yes" was pressed.

        The button labels come from GTK itself (`YES_NO`): they are already translated into the
        system language, and they are the same words as in the other dialogs.
        """
        dlg = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
        )
        dlg.set_property("text", question)
        dlg.set_default_response(Gtk.ResponseType.YES)
        resp = dlg.run()
        dlg.destroy()
        return resp == Gtk.ResponseType.YES

    def _ask_text(self, title, label, initial=""):
        dlg = Gtk.Dialog(title=title, transient_for=self, modal=True)
        dlg.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        dlg.add_button(_("Save"), Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        box = dlg.get_content_area()
        box.set_border_width(10)
        box.add(Gtk.Label(label=label, xalign=0))
        entry = Gtk.Entry()
        entry.set_text(initial)
        entry.set_activates_default(True)
        box.add(entry)
        dlg.show_all()
        resp = dlg.run()
        text = entry.get_text()
        dlg.destroy()
        return text.strip() if resp == Gtk.ResponseType.OK else ""

    def _ask_choice(self, title, label, options):
        dlg = Gtk.Dialog(title=title, transient_for=self, modal=True)
        dlg.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        dlg.add_button(_("Delete"), Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        box = dlg.get_content_area()
        box.set_border_width(10)
        box.add(Gtk.Label(label=label, xalign=0))
        combo = Gtk.ComboBoxText()
        for opt in options:
            combo.append_text(opt)
        combo.set_active(0)
        box.add(combo)
        dlg.show_all()
        resp = dlg.run()
        text = combo.get_active_text() or ""
        dlg.destroy()
        return text if resp == Gtk.ResponseType.OK else ""

    def load_profile(self, name):
        """Load the zones, rules and keys of a profile into the canvas as a draft."""
        try:
            zones, rules, ignore = read_profile(name, self.conf_path)
        except (ValueError, OSError, SystemExit) as exc:
            self.set_status(_("profile not read: {}").format(exc))
            return
        self.set_zones([z.copy() for z in zones])
        self.selected = 0 if self.zones else None
        self._set_extra("rules", rules)
        self._set_extra("ignore", ignore)
        self.select(self.selected)
        self.set_dirty(True)
        # A draft of this profile, not somebody's own layout: the Profiles menu marks it
        # until the first edit (set_dirty above cleared the mark, so set it afterwards).
        self.profile_source = name
        self.repaint_canvases()
        self.set_status(
            _("profile \"{}\": {} zones (don't forget to save)").format(name, len(self.zones))
        )

    def save_profile_dialog(self):
        if not self.zones:
            self.set_status(_("no zones - nothing to save"))
            return
        name = self._ask_text(_("Save profile"), _("Profile name"))
        if not name:
            return
        safe = sanitize_profile_name(name)
        if not safe:
            self.set_status(_("empty profile name"))
            return
        rules = self.extra_sections.get("rules", [])
        ignore = self.extra_sections.get("ignore", [])
        try:
            path = save_profile(safe, self.zones, rules, self.conf_path, ignore=ignore)
        except (ValueError, OSError) as exc:
            self.set_status(_("profile not saved: {}").format(exc))
            return
        self.refresh_workspace_hint()
        self.set_status(_("profile \"{}\" saved: {}").format(safe, path))

    def workspace_profiles_dialog(self):
        """The "Workspace profiles" dialog: which profile each workspace uses.

        There are as many rows as there are workspaces in Cinnamon (`_NET_NUMBER_OF_DESKTOPS`),
        without X — four (:data:`zone_config.WORKSPACE_DESKTOPS_DEFAULT`). In
        the drop-down list — the saved profiles and the "default set" (no profile).
        Only the `[workspaces]` section is written, through `save_workspace_map`: foreign
        sections of the file stay in place, and `extra_sections` is re-read
        so that the next Ctrl+S does not roll it back.
        """
        try:
            mapping = load_workspace_map(self.conf_path)
        except (SystemExit, ValueError, OSError) as exc:
            self.set_status(_("workspace profiles not read: {}").format(exc))
            return
        rows = workspace_dialog_rows(mapping, list_profiles(self.conf_path), desktops_count())
        dlg = Gtk.Dialog(title=_("Workspace profiles"), transient_for=self, modal=True)
        dlg.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        dlg.add_button(_("Save"), Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        grid = Gtk.Grid(row_spacing=6, column_spacing=8, border_width=10)
        dlg.get_content_area().add(grid)
        hint = Gtk.Label(
            label=_(
                "A profile gives a workspace its zone grid; \"default set\" - a workspace without a profile."
            ),
            xalign=0,
        )
        hint.get_style_context().add_class("dim-label")
        grid.attach(hint, 0, 0, 2, 1)
        combos = []
        line = 1
        for number, profile, options, warning in rows:
            grid.attach(Gtk.Label(label=_("Workspace {}").format(number), xalign=0), 0, line, 1, 1)
            combo = Gtk.ComboBoxText()
            for option in options:
                combo.append_text(option)
            combo.set_active(options.index(profile if profile is not None else WORKSPACE_SHARED))
            grid.attach(combo, 1, line, 1, 1)
            combos.append((number, combo))
            line += 1
            if warning:
                note = Gtk.Label(label=warning, xalign=0)
                note.set_line_wrap(True)
                note.set_max_width_chars(60)
                note.get_style_context().add_class("dim-label")
                grid.attach(note, 1, line, 1, 1)
                line += 1
        dlg.show_all()
        resp = dlg.run()
        chosen = {}
        for number, combo in combos:
            text = combo.get_active_text() or WORKSPACE_SHARED
            if text != WORKSPACE_SHARED:
                chosen[number] = text
        dlg.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        try:
            save_workspace_map(self.conf_path, chosen)
        except (ValueError, OSError) as exc:
            self.set_status(_("workspace profiles not saved: {}").format(exc))
            return
        self.sync_workspace_extra()
        self.refresh_workspace_hint()
        self.set_status(
            _("workspace profiles saved: {} - bindings: {}").format(
                self.conf_path, len(chosen)
            )
        )

    def monitor_names(self):
        """The output names in the order of `xrandr --listmonitors` — the row order of the dialog.

        Read anew on every opening: a screen could have been connected after the editor
        started, and `self.outputs` is a snapshot from the moment of start. Without X and without xrandr
        the snapshot stays: the dialog shows the records from `[monitors]` anyway.
        """
        try:
            names = [name for name, _rect in zt.monitor_outputs()]
        except (SystemExit, OSError):
            names = []
        return names or [name for name, _rect in self.outputs]

    def monitor_profiles_dialog(self):
        """The "Monitor profiles" dialog: which profile each output uses.

        There are as many rows as there are outputs `xrandr --listmonitors` sees, plus the records
        from `[monitors]` about outputs that are not there right now: they are visible and can be fixed
        or removed. In the drop-down list — the saved profiles and the "default set"
        (no binding). The rows go in xrandr order, and that is the order the section is written in:
        the profile of the first screen settles the dispute on a merge (`profile use-monitors`).
        Only `[monitors]` is written, through `save_monitor_map`; foreign sections of the file
        stay in place, and `extra_sections` is re-read so that the next Ctrl+S
        does not roll it back. "Cancel" writes nothing.
        """
        try:
            mapping = load_monitor_map(self.conf_path)
        except (SystemExit, ValueError, OSError) as exc:
            self.set_status(_("monitor profiles not read: {}").format(exc))
            return
        rows = monitor_dialog_rows(
            mapping, list_profiles(self.conf_path), self.monitor_names()
        )
        if not rows:
            self.set_status(_("no monitor in sight - nothing to bind a profile to"))
            return
        dlg = Gtk.Dialog(title=_("Monitor profiles"), transient_for=self, modal=True)
        dlg.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        dlg.add_button(_("Save"), Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        grid = Gtk.Grid(row_spacing=6, column_spacing=8, border_width=10)
        dlg.get_content_area().add(grid)
        hint = Gtk.Label(
            label=_(
                "A profile gives a monitor its zone grid; \"default set\" - a monitor without a binding. The topmost monitor settles a dispute if profiles differ."
            ),
            xalign=0,
        )
        hint.set_line_wrap(True)
        hint.set_max_width_chars(60)
        hint.get_style_context().add_class("dim-label")
        grid.attach(hint, 0, 0, 2, 1)
        combos = []
        line = 1
        for output, profile, options, warning, on_screen in rows:
            title = output if on_screen else f"{output} — {MONITOR_OFFLINE_NOTE}"
            grid.attach(Gtk.Label(label=title, xalign=0), 0, line, 1, 1)
            combo = Gtk.ComboBoxText()
            for option in options:
                combo.append_text(option)
            combo.set_active(options.index(profile if profile is not None else MONITOR_SHARED))
            grid.attach(combo, 1, line, 1, 1)
            combos.append((output, combo))
            line += 1
            if warning:
                note = Gtk.Label(label=warning, xalign=0)
                note.set_line_wrap(True)
                note.set_max_width_chars(60)
                note.get_style_context().add_class("dim-label")
                grid.attach(note, 1, line, 1, 1)
                line += 1
        dlg.show_all()
        resp = dlg.run()
        chosen = {}
        for output, combo in combos:
            text = combo.get_active_text() or MONITOR_SHARED
            if text != MONITOR_SHARED:
                chosen[output] = text
        dlg.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        try:
            save_monitor_map(self.conf_path, chosen)
        except (ValueError, OSError) as exc:
            self.set_status(_("monitor profiles not saved: {}").format(exc))
            return
        self.sync_monitor_extra()
        self.refresh_workspace_hint()
        self.set_status(
            _("monitor profiles saved: {} - bindings: {}").format(
                self.conf_path, len(chosen)
            )
        )

    def sync_workspace_extra(self):
        """Re-read `[workspaces]` into the "foreign" sections — so that Ctrl+S does not roll it back.

        The other sections are not touched in memory: `[rules]` may hold a
        draft loaded from a profile and not saved yet.
        """
        self.sync_extra_section(WORKSPACES_SECTION)

    def sync_monitor_extra(self):
        """Re-read `[monitors]` into the "foreign" sections — so that Ctrl+S does not roll it back."""
        self.sync_extra_section(MONITORS_SECTION)

    def sync_extra_section(self, section):
        """Update one foreign section in memory from the file, leaving the others alone."""
        try:
            body = load_extra_sections(self.conf_path, sections=[section]).get(section)
        except OSError:
            return
        if body:
            self.extra_sections[section] = body
        else:
            self.extra_sections.pop(section, None)

    def remove_profile_dialog(self):
        names = list_profiles(self.conf_path)
        if not names:
            return
        name = self._ask_choice(_("Delete profile"), _("Profile"), names)
        if not name:
            return
        try:
            remove_profile(name, self.conf_path)
        except (ValueError, OSError) as exc:
            self.set_status(_("profile not deleted: {}").format(exc))
            return
        self.refresh_workspace_hint()
        self.set_status(_("profile \"{}\" deleted").format(name))

    def on_save(self):
        """Save the shared set and the monitor sections.

        ``False`` — the config was not written (rules refer to missing zones).
        """
        if self.edit_workspace is not None:
            return self._save_workspace()
        if not self.default_zones:
            self.set_status(_(
                "the default set [zones] has no zones - add a zone on a monitor that inherits it (or in its sections)"
            ))
            return False
        dangling = missing_rule_targets(self.extra_sections, self._all_zone_names())
        if dangling:
            self.set_status(_dangling_rules_status(dangling))
            return False
        plan = geom.save_plan(
            self.default_zones,
            self._all_drafts(),
            self.edited,
            onscreen={name for name, rect in self.combo_entries if rect is not None},
            existing=self.file_own,
        )
        try:
            geom.apply_save_plan(self.conf_path, self.default_zones, plan, self.extra_sections)
        except OSError as exc:
            self.set_status(_("write error: {}").format(exc))
            return False
        write, drop = plan
        self.file_own = (self.file_own | set(write)) - set(drop)
        self.edited.clear()
        self.set_dirty(False)
        self.set_status(
            _(
                "saved: {} - [zones]: {} zones, own sets: {}. Hotkeys are applied with the \"hotkeys\" button."
            ).format(self.conf_path, len(self.default_zones), len(write))
        )
        return True

    def _save_workspace(self):
        """Write this workspace's sets, rules and exclusions; explicitly and only on Save."""
        if not self.default_zones:
            self.set_status(_("this workspace has no zones - add a zone before saving"))
            return False
        dangling = missing_rule_targets(self.extra_sections, self._all_zone_names())
        if dangling:
            self.set_status(_dangling_rules_status(dangling))
            return False
        monitor_sets = {
            name: zones
            for name, zones in self.sets.items()
            if name != self.default_monitor
            and (name in self.file_own or name in self.edited)
        }
        workspace = self.edit_workspace
        try:
            from zone_config import save_workspace_editor_state

            name = save_workspace_editor_state(
                self.conf_path,
                workspace,
                self.default_zones,
                monitor_sets,
                self.extra_sections,
            )
        except (ImportError, AttributeError, SystemExit, ValueError, OSError, RuntimeError) as exc:
            self.set_status(_("workspace layout not saved: {}").format(exc))
            return False
        self.file_own = set(monitor_sets)
        self.edited.clear()
        self.set_dirty(False)
        self._refresh_shared_workspace_map()
        self.refresh_workspace_hint()
        self.set_status(_("Workspace {} saved: {}").format(workspace + 1, name))
        return True

    def _refresh_shared_workspace_map(self):
        """Re-read [workspaces] so a later Shared save cannot write the old map over it."""
        target = None
        if self._shared_canvas_state is not None:
            target = self._shared_canvas_state["extra_sections"]
        elif self.edit_workspace is None:
            target = self.extra_sections
        if target is None:
            return
        try:
            lines = load_extra_sections(
                self.conf_path, sections=["workspaces"]
            ).get("workspaces")
        except (SystemExit, ValueError, OSError):
            return
        if lines:
            target["workspaces"] = lines
        else:
            target.pop("workspaces", None)

    def on_hotkeys(self):
        if not self.on_save():
            return
        r = subprocess.run(
            [sys.executable, HOTKEYS, "--conf", self.conf_path],
            text=True,
            capture_output=True,
        )
        msg = (r.stdout or r.stderr).strip().splitlines()
        self.set_status(_("shortcuts: {}").format(msg[0] if msg else _("without output")))

    def rebuild_target_menu(self):
        """The "To monitor…" menu: a monitor → the zones of its set."""
        for child in self.target_box.get_children():
            self.target_box.remove(child)
        shown = 0
        for name, rect in self.combo_entries:
            if rect is None:
                continue  # a window cannot be placed into a disconnected output
            zones = self._draft(name)
            head = Gtk.Label(xalign=0)
            head.set_markup(f"<b>{name}</b> — {rect[2]}×{rect[3]}")
            self.target_box.pack_start(head, False, False, 0)
            if not zones:
                empty = Gtk.Label(label=_("   no zones"), xalign=0)
                empty.get_style_context().add_class("dim-label")
                self.target_box.pack_start(empty, False, False, 0)
            for z in zones:
                btn = Gtk.ModelButton()
                btn.set_label(f"{z.name}   {z.w:.0%}×{z.h:.0%}")
                btn.connect(
                    "clicked", lambda _w, zn=z.name, mn=name: self.apply_on_monitor(zn, mn)
                )
                self.target_box.pack_start(btn, False, False, 0)
            shown += 1
        if not shown:
            self.target_box.pack_start(Gtk.Label(label=_("no monitors"), xalign=0), False, False, 0)
        self.target_box.show_all()

    def apply_on_monitor(self, zone, monitor):
        """Place the active window into a zone of the monitor's set through ``apply --monitor``."""
        if self.dirty and not self.on_save():
            return
        self._apply(zone, monitor)

    def _apply(self, zone, monitor=None):
        """Run ``zone-tiler.py apply`` (with the monitor, if given) and report the result.

        ``--conf`` — the file opened in the editor, and ``--workspace conf``
        suppresses the "workspace → profile" mapping: the canvas shows the zones of
        ``zones.conf`` itself, so the check must count the same grid, otherwise the window
        would go to a zone from the profile of the current workspace.
        """
        cmd = [sys.executable, ZONEBIN, "apply", zone, "--verify",
               "--conf", self.conf_path, "--workspace", "conf"]
        if monitor:
            cmd += ["--monitor", monitor]
        r = subprocess.run(cmd, text=True, capture_output=True)
        out = (r.stdout or r.stderr).strip().replace("\n", " | ")
        if monitor:
            self.set_status(_("check \"{zone}\" on {monitor}: {out}").format(
                zone=zone, monitor=monitor, out=out))
        else:
            self.set_status(_("check \"{zone}\": {out}").format(zone=zone, out=out))

    def on_test(self):
        if self.selected is None:
            self.set_status(_("choose a zone"))
            return
        if not self.on_save():
            return
        self._apply(self.zones[self.selected].name)

    def on_edit_desktop(self, *_unused):
        """Open the current draft in a second canvas on this monitor's work area."""
        if self.desktop_window is not None:
            self.desktop_window.present()
            return
        outputs = zt.monitor_outputs()
        index = next((i for i, (name, _) in enumerate(outputs)
                      if name == self.current_monitor), None)
        if index is None:
            self.set_status(_("Connect this monitor to edit on the desktop"))
            return
        _name, physical = outputs[index]
        # The prefix exposed by GDK uses logical pixels, the editor model does not.
        x, y, width, height = zu.logical_rect(physical, zu.scale_at(zt.monitor_scales(), index))
        if min(width, height) <= 0:
            self.set_status(_("This monitor has no usable work area"))
            return
        self.combo_entries[self.monitor_index] = (self.current_monitor, physical)
        if self.canvas.drag is not None:
            self.canvas.end_drag()

        window = Gtk.Window(title=_("Editing the desktop layout"))
        window.set_transient_for(self)
        window.set_destroy_with_parent(True)
        window.set_modal(True)
        window.set_decorated(False)
        window.set_skip_taskbar_hint(True)
        window.set_keep_above(True)
        window.get_style_context().add_class("desktop-edit")
        screen = window.get_screen()
        visual = (
            screen.get_rgba_visual()
            if cairo is not None and screen is not None and screen.is_composited()
            else None
        )
        if visual is not None:
            window.set_visual(visual)
            window.set_app_paintable(True)
            window.get_style_context().add_class("desktop-edit-translucent")
        window.set_default_size(width, height)
        window.move(x, y)

        overlay = Gtk.Overlay()
        canvas = Canvas(self, desktop=True, translucent=visual is not None)
        self._wire_canvas(canvas)
        overlay.add(canvas)
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.get_style_context().add_class("editor-header")
        header.set_halign(Gtk.Align.CENTER)
        header.set_valign(Gtk.Align.START)
        label = Gtk.Label(label=_("Editing draft: {}").format(self.current_monitor), xalign=0)
        label.set_max_width_chars(30)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        header.pack_start(label, False, False, 0)
        # The same switch as the header's: this window is modal, so it needs its own way out.
        overlay_toggle = Gtk.ToggleButton(label=_("On screen"))
        overlay_toggle.set_tooltip_text(_("Close the live draft canvas"))
        overlay_toggle.set_active(True)
        overlay_toggle.connect("toggled", self.on_overlay_on_screen_toggled)
        header.pack_start(overlay_toggle, False, False, 0)
        overlay.add_overlay(header)
        window.add(overlay)
        window.connect("key-press-event", self.on_desktop_key)
        window.connect("destroy", self.on_desktop_destroy)
        self.desktop_window = window
        self.desktop_canvas = canvas
        self.desktop_on_screen_btn = overlay_toggle
        if screen is not None:
            self._desktop_screen_handler = (
                screen, screen.connect("monitors-changed", self.close_desktop_edit),
            )
        window.show_all()
        window.present()
        canvas.grab_focus()
        self.repaint_canvases()
        self._sync_on_screen_button()

    def on_on_screen_toggled(self, button):
        """The header switch: open the live draft canvas, but never save or switch."""
        if self._syncing_on_screen:
            return
        if button.get_active() and self.desktop_window is None:
            self.on_edit_desktop()
        elif not button.get_active() and self.desktop_window is not None:
            self.close_desktop_edit()
        self._sync_on_screen_button()

    def _sync_on_screen_button(self):
        button = getattr(self, "on_screen_btn", None)
        if button is None:
            return
        self._syncing_on_screen = True
        try:
            button.set_active(self.desktop_window is not None)
        finally:
            self._syncing_on_screen = False

    def on_overlay_on_screen_toggled(self, button):
        """The modal overlay's own switch: leave the draft as it is."""
        if not button.get_active():
            self.close_desktop_edit()

    def on_desktop_key(self, _window, event):
        if event.keyval == Gdk.KEY_Escape:
            self.close_desktop_edit()
            return True
        if event.keyval == Gdk.KEY_z and _canonical_mods(event.state) == Gdk.ModifierType.CONTROL_MASK:
            return self.undo_drag()
        return False

    def close_desktop_edit(self, *_unused):
        """Exit the second view, keeping finished gestures in the draft."""
        if self.desktop_window is not None:
            self.desktop_canvas.cancel_drag()
            self.desktop_window.destroy()

    def on_desktop_destroy(self, _window):
        if self.desktop_canvas is not None:
            self.desktop_canvas.cancel_drag()
        self.desktop_canvas = None
        self.desktop_on_screen_btn = None
        self.desktop_window = None
        if self._desktop_screen_handler is not None:
            screen, handler = self._desktop_screen_handler
            self._desktop_screen_handler = None
            screen.disconnect(handler)
        self._sync_on_screen_button()

    def on_show_grid(self):
        """Show (or hide) the zone grid over the live desktop: the picker owns that window.

        The grid reads the saved config, so unsaved canvas edits are not on it — the status
        line says so instead of leaving the difference to be discovered later.
        """
        command = [
            sys.executable,
            os.path.join(HERE, "zone-picker.py"),
            "--toggle",
            "--quiet",
            "--conf",
            os.path.abspath(self.conf_path),
        ]
        try:
            subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as exc:
            self.set_status(_("the desktop grid did not start: {}").format(exc))
            return
        if self.dirty:
            self.set_status(_("the desktop grid shows the saved layout — save to update it"))


# ---------------------------------------------------------------------- main


def theme_provider(theme):
    provider = Gtk.CssProvider()
    provider.load_from_data(theme.gtk_css().encode("utf-8"))
    return provider


def apply_theme(window, theme):
    """The editor's GTK sheet from the same tokens. A full GTK theme is a different product.

    A provider attached to a widget's style context styles that widget only, so the real window
    takes the sheet on its screen (all descendants follow). The `--shot` path moves the contents
    into a `Gtk.OffscreenWindow`, which is not on any screen — there the sheet goes on every
    widget of the tree (see :func:`apply_theme_tree`). The returned provider is kept by the
    editor, so a new palette is applied by reloading it instead of stacking a second one.
    """
    provider = theme_provider(theme)
    screen = window.get_screen()
    if screen is None:
        return None
    Gtk.StyleContext.add_provider_for_screen(
        screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    return provider


def apply_theme_tree(root, theme):
    """The same sheet on every widget of a tree: what an offscreen snapshot needs."""
    provider = theme_provider(theme)
    stack = [root]
    while stack:
        widget = stack.pop()
        widget.get_style_context().add_provider(
            provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        if isinstance(widget, Gtk.Container):
            stack.extend(widget.get_children())


def main():
    Gtk.Window.set_default_icon_name("gridsnap")
    ap = argparse.ArgumentParser(description=_("Gridsnap - visual zone grid editor"))
    ap.add_argument("--conf", default=CONF)
    ap.add_argument(
        "--shot",
        help=_("save an interface snapshot to PNG and exit (for checking)"),
    )
    ap.add_argument("--monitor", type=int, default=0)
    args = ap.parse_args()
    theme = zone_theme.load_editor_theme(args.conf)

    if args.shot:
        win = Gtk.OffscreenWindow()
        win.set_size_request(1140, 720)
        ed = Editor(args.conf, theme)
        ed.select_monitor_index(args.monitor)
        # the editor is a window of its own; for a snapshot we move its contents offscreen
        child = ed.get_child()
        ed.remove(child)
        win.add(child)
        win.show_all()
        # OffscreenWindow is not on a screen, so the screen-wide sheet never reaches it: paint the
        # tree itself, which is also what the snapshot shows.
        apply_theme_tree(win, theme)
        for _unused in range(40):
            while Gtk.events_pending():
                Gtk.main_iteration()
        pixbuf = win.get_pixbuf()
        pixbuf.savev(args.shot, "png", [], [])
        print(_("snapshot saved: {}").format(args.shot))
        return

    ed = Editor(args.conf, theme)
    ed.select_monitor_index(args.monitor)
    ed.show_all()
    ed.connect("destroy", Gtk.main_quit)
    Gtk.main()


if __name__ == "__main__":
    main()
