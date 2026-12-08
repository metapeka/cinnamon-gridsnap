"""GTK workspace startup editor."""

from dataclasses import replace
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
# PyGObject does not ship type-checking stubs — import without a check.
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402  # type: ignore

import zone_menu  # noqa: E402  (the same inset/gap idea as the layout thumbnails)
import zone_workspace_start as workspace_start  # noqa: E402
from zone_i18n import _  # noqa: E402
from zone_workspace_start_live import STATUS as _STATUS  # noqa: E402  (the report's wording)


# The bound of the recipe text fields. Keeping it here as well means the editor cannot
# build a title the core would reject instead of telling the person about it.
MAX_FIELD = 255

# A ComboBoxText id for "no application"; a desktop ID always ends in ".desktop", so it
# cannot collide with an installed application.
NO_APP = "workspace-start:no-application"

# A placeholder row shown when the search finds nothing; selecting it changes nothing.
NO_MATCH = "workspace-start:no-matching-applications"

# Answers of the "unsaved changes" question. They live outside Gtk.ResponseType so a
# button of the dialog itself can never be mistaken for one of them.
ANSWER_CANCEL = 101
ANSWER_DISCARD = 102
ANSWER_SAVE = 103

# One colour per preview status; the text itself comes from zone_workspace_start_live.
STATUS_COLOURS = {
    "ready": (0.38, 0.72, 0.83, 0.92),
    "existing": (0.38, 0.72, 0.83, 0.50),
    "no-target": (0.55, 0.55, 0.55, 0.80),
    "no-app": (0.85, 0.55, 0.24, 0.90),
    "invalid-resource": (0.85, 0.55, 0.24, 0.90),
    "unsupported-resource": (0.85, 0.55, 0.24, 0.90),
    "missing-resource": (0.85, 0.55, 0.24, 0.90),
    "ambiguous": (0.85, 0.55, 0.24, 0.90),
}
DEFAULT_COLOUR = (0.55, 0.55, 0.55, 0.10)


def _label(text="", *, dim=False, wrap=False):
    """A plain label: no markup, no mnemonic unless the caller asks for one."""
    label = Gtk.Label(label=text, xalign=0)
    label.set_line_wrap(wrap)
    label.set_selectable(False)
    if dim:
        label.get_style_context().add_class("dim-label")
    return label


def _mnemonic_label(text, widget):
    """A label with an underline mnemonic and the control it focuses."""
    label = Gtk.Label(label=text, xalign=0, use_underline=True)
    label.set_mnemonic_widget(widget)
    return label


def _status_text(code):
    """The human wording of one core status code; an unknown code stays visible."""
    if not code:
        return _("Not checked")
    return _STATUS.get(code, str(code))


def _next_action_text(key):
    """The human next step for a remediation key, or None."""
    return {
        "layout": _("Check the monitor and zone."),
        "resource": _("Check the path and application support."),
        "match": _("Narrow the window title filter."),
        "workspace": _("Return to the saved workspace."),
        "open": _("Open the assigned app on this workspace."),
        "missing-monitor": _("Reconnect the assigned monitor."),
        "missing-zone": _("Choose a zone that still exists."),
    }.get(key)


def _attention_text(values):
    """The compact cause breakdown; empty when nothing needs attention."""
    labels = {
        "layout": _("Layout"),
        "app": _("Applications"),
        "window": _("Windows"),
        "workspace": _("Workspace"),
        "other": _("Other"),
    }
    return " · ".join(
        "{}: {}".format(labels[cause], count)
        for cause, count in workspace_start.attention_groups(values)
        if count
    )


def _normalized(recipes):
    """The UI's copy of a recipe mapping: integer workspaces, no empty buckets."""
    if not isinstance(recipes, dict):
        raise ValueError(_("Workspace recipes must be a mapping."))
    result = {}
    for workspace, slots in recipes.items():
        try:
            number = int(workspace)
        except (TypeError, ValueError) as exc:
            raise ValueError(_("A workspace number is invalid: {}").format(workspace)) from exc
        if slots is None:
            continue
        if isinstance(slots, (str, bytes)) or not isinstance(slots, (list, tuple)):
            raise ValueError(_("A workspace must hold a list of recipes."))
        if slots:
            result[number] = list(slots)
    return result


def _app_name(meta, app_id):
    """The localized name of an installed application, or the desktop ID."""
    entry = meta.get(app_id)
    return entry[0] if entry else app_id


def _app_combo_label(meta, app_id):
    """A compact plain label for the application chooser."""
    entry = meta.get(app_id)
    if entry is None:
        return _("{} — not installed").format(app_id)
    name, _startup_class, installed = entry
    if installed:
        return name if name == app_id else "{} ({})".format(name, app_id)
    return _("{} — not installed").format(name if name != app_id else app_id)


_FALLBACK_APP_ICONS = ("application-x-executable", "applications-other-symbolic")


def _desktop_app_icon(app_id):
    """The installed metadata icon for ``app_id``; a plain theme fallback otherwise."""
    try:
        info = Gio.DesktopAppInfo.new(app_id)
        icon = info.get_icon() if info is not None else None
    except Exception:
        icon = None
    if icon is not None:
        return icon
    theme = Gtk.IconTheme.get_default()
    for name in _FALLBACK_APP_ICONS:
        if theme.has_icon(name):
            return Gio.ThemedIcon.new(name)
    return Gio.ThemedIcon.new(_FALLBACK_APP_ICONS[0])


def _ordered_apps(meta, app_ids, query):
    """Application IDs matching query: name prefixes first, then by display name."""
    query = (query or "").strip()
    if not query:
        return list(app_ids)
    needle = query.casefold()
    ranked = []
    for app_id in app_ids:
        name = _app_name(meta, app_id)
        folded = name.casefold()
        if folded.startswith(needle):
            rank = 0
        elif needle in folded or needle in app_id.casefold():
            rank = 1
        else:
            continue
        ranked.append((rank, folded, app_id.casefold(), app_id))
    ranked.sort()
    return [item[3] for item in ranked]


class _ZoneCanvas(Gtk.DrawingArea):
    """A proportional picture of one monitor's zones, with the assignment captions.

    The rectangles the backend reports are in output pixels; the union of those
    rectangles is the drawable area, so a layout on a second monitor with a non-zero
    origin still fills the picture. The gaps and the frame are the same idea as
    ``zone_menu.thumb_rects``, without needing the GTK-free proxy objects.
    """

    def __init__(self, on_select):
        super().__init__()
        self._on_select = on_select
        self._zones = []
        self._labels = {}
        self._statuses = {}
        self.selected = None
        self._hits = []
        self.set_size_request(-1, 190)
        self.set_tooltip_text(_("Click a zone to edit the application assigned to it."))
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("draw", self._draw)
        self.connect("button-press-event", self._pressed)

    def set_data(self, zones, labels, statuses, selected):
        self._zones = list(zones.items())
        self._labels = dict(labels)
        self._statuses = dict(statuses)
        self.selected = selected
        self.queue_draw()

    def set_selected(self, zone):
        self.selected = zone
        self.queue_draw()

    def _draw(self, _widget, context):
        allocation = self.get_allocation()
        width = max(1, allocation.width)
        height = max(1, allocation.height)
        style = self.get_style_context()
        foreground = style.get_color(Gtk.StateFlags.NORMAL)

        context.set_source_rgba(0.5, 0.5, 0.5, 0.08)
        context.paint()

        context.set_source_rgba(0.45, 0.45, 0.45, 0.55)
        context.set_line_width(1.0)
        context.rectangle(0.5, 0.5, max(1.0, width - 1.0), max(1.0, height - 1.0))
        context.stroke()

        if not self._zones:
            self._hits = []
            self._text(
                context, _("No zone layout for this monitor."),
                10.0, height / 2.0, foreground, 10.0,
            )
            return False

        inset = max(float(zone_menu.THUMB_INSET), 8.0)
        gap = max(float(zone_menu.THUMB_GAP), 2.0)
        inner_width = max(1.0, width - 2.0 * inset)
        inner_height = max(1.0, height - 2.0 * inset)
        rects = [rect for _, rect in self._zones]
        left = min(x for x, _, _, _ in rects)
        top = min(y for _, y, _, _ in rects)
        span_w = max(1, max(x + w for x, _, w, _ in rects) - left)
        span_h = max(1, max(y + h for _, y, _, h in rects) - top)
        scale = min(inner_width / span_w, inner_height / span_h)
        start_x = (width - span_w * scale) / 2
        start_y = (height - span_h * scale) / 2
        hits = []
        for zone, (px, py, pw, ph) in self._zones:
            x = start_x + (px - left) * scale
            y = start_y + (py - top) * scale
            w = max(1.0, pw * scale - gap)
            h = max(1.0, ph * scale - gap)
            hits.append((zone, x, y, w, h))

            context.set_source_rgba(*DEFAULT_COLOUR)
            context.rectangle(x, y, w, h)
            context.fill_preserve()
            context.set_source_rgba(0.35, 0.35, 0.35, 0.75)
            context.set_line_width(1.0)
            context.stroke()

            if zone == self.selected:
                context.set_source_rgba(0.38, 0.72, 0.83, 1.0)
                context.set_line_width(2.5)
                context.rectangle(x, y, w, h)
                context.stroke()
        self._hits = hits

        for zone, x, y, w, h in hits:
            context.save()
            context.rectangle(x + 2.0, y + 2.0, max(1.0, w - 4.0), max(1.0, h - 4.0))
            context.clip()
            name = str(zone)
            app = self._labels.get(zone, "")
            code = self._statuses.get(zone, "")
            if code in STATUS_COLOURS:
                context.set_source_rgba(*STATUS_COLOURS[code])
                context.arc(x + w - 10.0, y + 10.0, 3.5, 0, 6.28319)
                context.fill()
            self._text(context, name, 7.0 + x, 15.0 + y, foreground, 11.0)
            if h >= 34.0:
                self._text(
                    context, app or _("No application"),
                    7.0 + x, 33.0 + y, foreground, 12.0,
                )
            if h >= 52.0:
                self._text(
                    context, _status_text(code),
                    7.0 + x, 49.0 + y, foreground, 10.0,
                )
            context.restore()
        return False

    @staticmethod
    def _ellipsize(context, text, max_width):
        """Cut a caption to the width of its zone; the tail goes, not the start."""
        text = str(text).replace("\n", " ")
        if max_width <= 1.0 or not text:
            return "" if max_width <= 1.0 else text
        if context.text_extents(text)[4] <= max_width:
            return text
        low, high = 0, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            candidate = text[:middle] + "\u2026"
            if context.text_extents(candidate)[4] <= max_width:
                low = middle
            else:
                high = middle - 1
        return text[:low] + "\u2026" if low else ""

    def _text(self, context, text, x, y, colour, size):
        context.save()
        context.select_font_face("Sans")
        context.set_font_size(size)
        context.set_source_rgba(colour.red, colour.green, colour.blue, 0.95)
        fitted = self._ellipsize(context, text, max(0.0, self.get_allocated_width() - x - 4.0))
        if fitted:
            context.move_to(x, y)
            context.show_text(fitted)
        context.restore()

    def _pressed(self, _widget, event):
        if event.button != 1:
            return False
        chosen = None
        for zone, x, y, w, h in reversed(self._hits):
            if x <= event.x <= x + w and y <= event.y <= y + h:
                chosen = zone
                break
        self._on_select(chosen)
        return True


class _WorkspacePage:
    """One notebook tab: a monitor chooser, the zone picture and one zone's editor."""

    def __init__(self, dialog, workspace):
        self.dialog = dialog
        self.workspace = workspace
        self.output = None
        self.outputs = {}
        self.zones = {}
        self.selected = None
        self.draft_app = None
        self.status_by_slot = {}
        self.zone_status = {}
        self.output_error = None
        self.preview_error = None
        self.save_error = None
        self.updating = False
        self.row_slots = {}

        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.root.set_border_width(10)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.output_combo = Gtk.ComboBoxText()
        self.output_combo.set_name("workspace-start-output")
        self.output_combo.set_hexpand(True)
        top.pack_start(_mnemonic_label(_("_Monitor:"), self.output_combo), False, False, 0)
        top.pack_start(self.output_combo, True, True, 0)
        self.root.pack_start(top, False, False, 0)

        self.notice = _label("", dim=True, wrap=True)
        self.notice.set_no_show_all(True)
        self.root.pack_start(self.notice, False, False, 0)

        frame = Gtk.Frame()
        frame.set_shadow_type(Gtk.ShadowType.IN)
        self.canvas = _ZoneCanvas(self._canvas_selected)
        frame.add(self.canvas)
        frame.set_vexpand(True)
        self.root.pack_start(frame, True, True, 0)

        selector = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.zone_combo = Gtk.ComboBoxText()
        self.zone_combo.set_name("workspace-start-zone")
        selector.pack_start(_mnemonic_label(_("_Zone:"), self.zone_combo), False, False, 0)
        selector.pack_start(self.zone_combo, False, False, 0)
        self.zone_status_label = _label("", dim=True, wrap=True)
        selector.pack_start(self.zone_status_label, True, True, 0)
        self.root.pack_start(selector, False, False, 0)

        self.editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.editor.set_no_show_all(True)
        grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        self.app_combo = Gtk.ComboBoxText()
        self.app_combo.set_name("workspace-start-app")
        self.app_combo.set_hexpand(True)
        grid.attach(_mnemonic_label(_("_Application:"), self.app_combo), 0, 0, 1, 1)
        grid.attach(self.app_combo, 1, 0, 1, 1)
        self.app_search = Gtk.SearchEntry()
        self.app_search.set_name("workspace-start-app-search")
        self.app_search.set_placeholder_text(_("Find application…"))
        self.app_search.set_tooltip_text(_("Filter by application name or desktop ID."))
        self.app_search.set_size_request(150, -1)
        self.app_search.get_accessible().set_name(_("Find application…"))
        grid.attach(self.app_search, 2, 0, 1, 1)
        # The bordered group covers the chooser and search columns only, so its rows
        # line up under the chooser rather than under the leading labels.
        # ``no_show_all`` keeps the editor's recursive show_all from resurrecting it.
        self.app_suggestions = Gtk.ListBox()
        self.app_suggestions.set_name("workspace-start-app-suggestions")
        self.app_suggestions.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.app_suggestions.set_activate_on_single_click(True)
        self.app_suggestions.connect("row-activated", self._suggestion_activated)
        suggestions_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        suggestions_box.set_border_width(4)
        suggestions_box.pack_start(self.app_suggestions, True, True, 0)
        self.app_suggestions_frame = Gtk.Frame(label=_("Suggestions"))
        self.app_suggestions_frame.set_shadow_type(Gtk.ShadowType.IN)
        self.app_suggestions_frame.set_no_show_all(True)
        self.app_suggestions_frame.add(suggestions_box)
        grid.attach(self.app_suggestions_frame, 1, 1, 2, 1)
        self.title_entry = Gtk.Entry()
        self.title_entry.set_name("workspace-start-title")
        self.title_entry.set_max_length(MAX_FIELD)
        self.title_entry.set_placeholder_text(_("Any window title"))
        self.title_entry.set_hexpand(True)
        grid.attach(_mnemonic_label(_("Window _title contains:"), self.title_entry), 0, 2, 1, 1)
        grid.attach(self.title_entry, 1, 2, 1, 1)
        self.resource_entry = Gtk.Entry()
        self.resource_entry.set_name("workspace-start-resource")
        self.resource_entry.set_placeholder_text(_("Absolute path or HTTP(S) URL"))
        self.resource_entry.set_tooltip_text(_("Open this file, directory, or URL in the selected application."))
        self.resource_entry.set_hexpand(True)
        grid.attach(_mnemonic_label(_("_Resource (optional):"), self.resource_entry), 0, 3, 1, 1)
        grid.attach(self.resource_entry, 1, 3, 1, 1)
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.use_window_btn = Gtk.Button(label=_("Use an open window…"))
        self.use_window_btn.set_name("workspace-start-window")
        self.clear_btn = Gtk.Button(label=_("Clear assignment"))
        self.clear_btn.set_name("workspace-start-clear")
        buttons.pack_start(self.use_window_btn, False, False, 0)
        buttons.pack_start(self.clear_btn, False, False, 0)
        self.class_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.class_row.set_no_show_all(True)
        self.class_entry = Gtk.Entry()
        self.class_entry.set_name("workspace-start-class")
        self.class_entry.set_max_length(MAX_FIELD)
        self.class_entry.set_placeholder_text(_("Window class"))
        self.class_entry.set_hexpand(True)
        self.class_apply_btn = Gtk.Button(label=_("Apply window class"))
        self.class_apply_btn.set_name("workspace-start-class-apply")
        self.class_apply_btn.set_sensitive(False)
        self.class_row.pack_start(self.class_entry, True, True, 0)
        self.class_row.pack_start(self.class_apply_btn, False, False, 0)
        self.class_entry.show()
        self.class_apply_btn.show()
        grid.attach(self.class_row, 1, 4, 1, 1)
        grid.attach(buttons, 1, 5, 1, 1)
        self.editor.pack_start(grid, False, False, 0)
        self.editor_note = _label("", dim=True, wrap=True)
        self.editor.pack_start(self.editor_note, False, False, 0)
        self.root.pack_start(self.editor, False, False, 0)

        assignments_frame = Gtk.Frame(label=_("Saved assignments"))
        assignments_frame.set_shadow_type(Gtk.ShadowType.IN)
        assignments_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        assignments_box.set_border_width(6)
        assignments_hint = _label(
            _("Assignments whose monitor or zone is no longer available can be cleared here."),
            dim=True, wrap=True,
        )
        assignments_box.pack_start(assignments_hint, False, False, 0)
        self.assignments = Gtk.ListBox()
        self.assignments.set_selection_mode(Gtk.SelectionMode.NONE)
        self.assignments.set_activate_on_single_click(True)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_size_request(-1, 108)
        scroller.add(self.assignments)
        assignments_box.pack_start(scroller, True, True, 0)
        assignments_frame.add(assignments_box)
        self.root.pack_start(assignments_frame, False, False, 0)

        self.result = _label("", wrap=True)
        self.result.set_no_show_all(True)
        self.root.pack_start(self.result, False, False, 0)

        self.last_run = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.last_run.set_no_show_all(True)
        self.root.pack_start(self.last_run, False, False, 0)
        self.retry_buttons = {}

        dialog.populate_app_combo(self.app_combo)
        self.output_combo.connect("changed", self._output_changed)
        self.zone_combo.connect("changed", self._zone_changed)
        self.app_combo.connect("changed", self._app_changed)
        self.app_search.connect("changed", self._app_search_changed)
        self.app_search.connect("key-press-event", self._app_search_key)
        self.title_entry.connect("changed", self._details_changed)
        self.resource_entry.connect("changed", self._details_changed)
        self.class_entry.connect(
            "changed", lambda entry: self.class_apply_btn.set_sensitive(bool(entry.get_text().strip()))
        )
        self.class_entry.connect("activate", lambda _entry: dialog.apply_manual_class(self))
        self.class_apply_btn.connect("clicked", lambda _button: dialog.apply_manual_class(self))
        self.use_window_btn.connect("clicked", lambda _button: dialog.use_open_window(self))
        self.clear_btn.connect("clicked", lambda _button: dialog.clear_selected(self))
        self.assignments.connect("row-activated", self._row_activated)

    # ------------------------------------------------------------- page signals

    def _output_changed(self, _combo):
        if self.updating:
            return
        self.dialog.change_output(self, self.output_combo.get_active_text())

    def _zone_changed(self, _combo):
        if self.updating:
            return
        self.dialog.select_zone(self, self.zone_combo.get_active_text())

    def _app_changed(self, _combo):
        if self.updating:
            return
        self.dialog.application_changed(self)

    def _app_search_changed(self, _entry):
        if self.updating:
            return
        self.dialog.refresh_app_combo(self)
        self._refresh_app_suggestions()

    def _app_icon(self, app_id):
        """A 24px image for ``app_id``; the dialog cache keeps resolved icons."""
        cache = self.dialog._app_icon_cache
        if app_id not in cache:
            cache[app_id] = _desktop_app_icon(app_id)
        image = Gtk.Image.new_from_gicon(cache[app_id], Gtk.IconSize.LARGE_TOOLBAR)
        image.set_pixel_size(24)
        return image

    def _suggestion_row(self, app_id):
        row = Gtk.ListBoxRow()
        row.app_id = app_id
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        if app_id is None:
            row.set_selectable(False)
            row.set_activatable(False)
            box.pack_start(_label(_("No matching applications"), dim=True), False, False, 0)
        else:
            box.pack_start(self._app_icon(app_id), False, False, 0)
            box.pack_start(
                _label(_app_combo_label(self.dialog._app_meta, app_id)), False, False, 0
            )
        row.add(box)
        return row

    def _refresh_app_suggestions(self):
        """Show up to five real matches under the chooser; never touch the recipe."""
        query = self.app_search.get_text()
        self.hide_app_suggestions()
        if not query.strip():
            return
        matches = _ordered_apps(self.dialog._app_meta, self.dialog._app_order, query)[:5]
        for app_id in matches or [None]:
            self.app_suggestions.add(self._suggestion_row(app_id))
        # ``show_all`` stops at the frame's no_show_all flag; show every part by hand.
        self.app_suggestions_frame.show()
        caption = self.app_suggestions_frame.get_label_widget()
        if caption is not None:
            caption.show()
        self.app_suggestions.get_parent().show()
        self.app_suggestions.show()
        for row in self.app_suggestions.get_children():
            row.show_all()

    def hide_app_suggestions(self):
        for row in self.app_suggestions.get_children():
            self.app_suggestions.remove(row)
        self.app_suggestions.hide()
        self.app_suggestions_frame.hide()

    def _suggestion_rows(self):
        return [
            row for row in self.app_suggestions.get_children()
            if getattr(row, "app_id", None)
        ]

    def _move_app_suggestion(self, step):
        rows = self._suggestion_rows()
        if not rows:
            return
        current = self.app_suggestions.get_selected_row()
        if current in rows:
            index = rows.index(current) + step
        else:
            index = 0 if step > 0 else len(rows) - 1
        self.app_suggestions.select_row(rows[max(0, min(len(rows) - 1, index))])

    def _activate_app_suggestion(self, row):
        app_id = getattr(row, "app_id", None)
        if app_id:
            self.dialog.choose_app_suggestion(self, app_id)

    def _suggestion_activated(self, _listbox, row):
        self._activate_app_suggestion(row)

    def _app_search_key(self, _entry, event):
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            # Enter always belongs to this entry: activate the highlighted row, or the
            # first match, and otherwise (including "no match") do nothing but consume it.
            if self.app_suggestions.get_visible():
                row = self.app_suggestions.get_selected_row()
                rows = self._suggestion_rows()
                if row not in rows:
                    row = rows[0] if rows else None
                if row is not None:
                    self._activate_app_suggestion(row)
            return True
        if event.keyval == Gdk.KEY_Escape:
            if self.app_search.get_text():
                self.app_search.set_text("")
                self.hide_app_suggestions()
                return True
            return False
        if event.keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            if not self.app_suggestions.get_visible():
                return False
            self._move_app_suggestion(-1 if event.keyval == Gdk.KEY_Up else 1)
            return True
        return False

    def _details_changed(self, _entry):
        if self.updating:
            return
        self.dialog.details_changed(self)

    def _canvas_selected(self, zone):
        self.dialog.select_zone(self, zone)

    def _row_activated(self, _listbox, row):
        slot = self.row_slots.get(row)
        if slot is not None:
            self.dialog.activate_slot(self, slot)

    # ------------------------------------------------------------- page helpers

    def set_notice(self, text, *, error=None):
        """Show one status line; ``error`` stores a persistent problem of this page."""
        if error is not None:
            self.save_error = error
        self.notice.set_text(text or "")
        self.notice.set_visible(bool(text))

    def set_result(self, text):
        self.result.set_text(text or "")
        self.result.set_visible(bool(text))

    def target_available(self, slot):
        for output, zones in self.outputs.items():
            if output.casefold() == slot.output.casefold():
                return slot.zone in zones
        return False


class _CapturePreviewDialog(Gtk.Dialog):
    """The read-only result of one desk capture; only OK adds its rows to the draft."""

    def __init__(self, parent, proposals, skipped, kept, app_meta):
        super().__init__(
            title=_("Remember this desk"), transient_for=parent, modal=True,
        )
        self.set_name("workspace-capture-preview")
        self.set_default_size(640, 420)
        self.proposals = tuple(proposals)
        self.skipped = skipped
        self.kept = kept
        self.rows = []

        content = self.get_content_area()
        content.set_border_width(10)
        content.set_spacing(8)
        summary = _label(
            _("New assignments: {new}. Skipped windows: {skipped}. Already assigned: {kept}.").format(
                new=len(self.proposals), skipped=skipped, kept=kept,
            ),
            wrap=True,
        )
        summary.set_name("workspace-capture-summary")
        content.pack_start(summary, False, False, 0)
        content.pack_start(
            _label(
                _("Existing assignments are kept; only empty zones can be added."),
                dim=True, wrap=True,
            ),
            False, False, 0,
        )

        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        for slot in self.proposals:
            row = Gtk.ListBoxRow()
            row.set_activatable(False)
            row.set_name("workspace-capture-row")
            holder = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            holder.set_border_width(4)
            monitor = _label(slot.output)
            monitor.set_width_chars(16)
            monitor.set_name("workspace-capture-monitor")
            holder.pack_start(monitor, False, False, 0)
            zone = _label(str(slot.zone))
            zone.set_width_chars(12)
            zone.set_name("workspace-capture-zone")
            holder.pack_start(zone, False, False, 0)
            application = _label(_app_combo_label(app_meta, slot.app))
            application.set_hexpand(True)
            application.set_name("workspace-capture-application")
            holder.pack_start(application, True, True, 0)
            row.add(holder)
            listbox.add(row)
            self.rows.append(row)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.set_size_request(-1, 220)
        scroller.add(listbox)
        content.pack_start(scroller, True, True, 0)

        # Cancel is the default: Enter must never add rows to the draft by accident.
        self.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        accept = self.add_button(_("Add to draft"), Gtk.ResponseType.OK)
        accept.set_name("workspace-capture-accept")
        accept.get_style_context().add_class("suggested-action")
        self.set_default_response(Gtk.ResponseType.CANCEL)


class _WorkspaceStartDialog(Gtk.Dialog):
    """The modal editor; one page per live workspace, Save/Run/Restore at the bottom."""

    def __init__(self, parent, backend, count, current, initial_workspace=None):
        super().__init__(
            title=_("Workspace startup"), transient_for=parent, modal=True,
        )
        self.set_name("workspace-start-dialog")
        self.set_default_size(940, 710)
        self.backend = backend
        self._destroyed = False
        self._window_destroyed = False
        self._running = False
        self._generation = 0
        self._retry_generation = 0
        self._retrying = None
        self._last_run = {}
        self._poll_id = None
        self._capturing = False
        self._capture_generation = 0
        self._capture_workspace = None

        loaded = backend.load()
        self._recipes = _normalized(loaded)
        self._saved = {workspace: list(slots) for workspace, slots in self._recipes.items()}
        self._dirty = False

        self._app_meta = {}
        self._app_order = []
        self._apps_error = None
        # Resolved desktop icons, including missing ones, are reused by every page.
        self._app_icon_cache = {}
        self._load_apps()

        self._total = self._desktop_total(count, current)
        self._initial_current = current
        content = self.get_content_area()
        content.set_spacing(8)
        content.set_border_width(8)

        intro = _label(
            _(
                "Assign installed applications to zones for each workspace. Start opens what "
                "is missing; Restore also moves matched open windows. Both only act on the "
                "active workspace."
            ),
            wrap=True,
        )
        content.pack_start(intro, False, False, 0)

        self.notebook = Gtk.Notebook()
        self.notebook.set_name("workspace-start-notebook")
        self.notebook.get_style_context().add_class("workspace-tabs")
        self.notebook.set_scrollable(True)
        self.notebook.set_vexpand(True)
        content.pack_start(self.notebook, True, True, 0)

        self._pages = []
        for workspace in range(self._total):
            page = _WorkspacePage(self, workspace)
            count = len(self._recipes.get(workspace, []))
            label = Gtk.Label(label=_("Workspace {}").format(workspace + 1))
            label.set_name("workspace-start-tab-{}".format(workspace))
            page.tab_label = label
            tab = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            tab.pack_start(label, False, False, 0)
            count_label = Gtk.Label(label=str(count) if count else "")
            count_label.set_name("workspace-start-tab-count-{}".format(workspace))
            count_label.set_no_show_all(True)
            count_label.set_visible(count > 0)
            tab.pack_start(count_label, False, False, 0)
            page.tab_count_label = count_label
            now_label = Gtk.Label(label=_("Now"))
            now_label.set_name("workspace-start-tab-now-{}".format(workspace))
            now_label.set_no_show_all(True)
            now_label.set_visible(False)
            tab.pack_start(now_label, False, False, 0)
            page.tab_now_label = now_label
            # ``show_all`` does not reliably reach every descendant of a custom
            # tab label; show the tab box and its title label explicitly.
            label.show()
            tab.show()
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.add(page.root)
            self.notebook.append_page(scroll, tab)
            self._pages.append(page)

        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.hint_label = _label("", dim=True, wrap=True)
        bottom.pack_start(self.hint_label, True, True, 0)
        self.dirty_label = _label("", dim=True)
        bottom.pack_start(self.dirty_label, False, False, 0)
        self.remember_btn = Gtk.Button(label=_("Remember this desk"))
        self.remember_btn.set_name("workspace-start-remember")
        self.remember_btn.set_tooltip_text(
            _("Read the windows of the active workspace into a preview. Nothing is saved until Save.")
        )
        self.remember_btn.connect("clicked", lambda _button: self.remember_desk())
        bottom.pack_start(self.remember_btn, False, False, 0)
        self.save_btn = Gtk.Button(label=_("Save"))
        self.save_btn.set_name("workspace-start-save")
        self.save_btn.connect("clicked", lambda _button: self.save())
        bottom.pack_start(self.save_btn, False, False, 0)
        self.run_btn = Gtk.Button(label=_("Start"))
        self.run_btn.set_name("workspace-start-run")
        self.run_btn.set_tooltip_text(_("Open the applications missing from the saved recipe."))
        self.run_btn.get_style_context().add_class("suggested-action")
        self.run_btn.connect("clicked", lambda _button: self.start(restore=False))
        bottom.pack_start(self.run_btn, False, False, 0)
        self.restore_btn = Gtk.Button(label=_("Restore"))
        self.restore_btn.set_name("workspace-start-restore")
        self.restore_btn.set_tooltip_text(
            _("Move matched open windows into their saved zones on the active workspace.")
        )
        self.restore_btn.connect("clicked", lambda _button: self.start(restore=True))
        bottom.pack_start(self.restore_btn, False, False, 0)
        content.pack_start(bottom, False, False, 0)

        self.add_button(_("Close"), Gtk.ResponseType.CLOSE)
        # Children must be visible for set_current_page() to take effect.
        self.notebook.show_all()
        self.notebook.set_current_page(
            self._initial_page(current, initial_workspace)
        )
        self.notebook.connect_after("switch-page", self._page_switched)
        self.connect("delete-event", self._delete_event)
        self.connect("destroy", self._destroyed_signal)

        for page in self._pages:
            self.rebuild_page(page)
        self._update_dirty()
        self._update_actions()
        self._poll_id = GLib.timeout_add_seconds(1, self._poll)

    # --------------------------------------------------------------- lifecycle

    @staticmethod
    def _desktop_total(count, current):
        try:
            total = int(count)
        except (TypeError, ValueError):
            total = 1
        total = max(1, total)
        if isinstance(current, int) and not isinstance(current, bool) and current >= total:
            total = current + 1
        return total

    def _initial_page(self, current, initial_workspace=None):
        """The opened tab: the editor's selected workspace, else the active one."""
        for workspace in (initial_workspace, current):
            if isinstance(workspace, int) and not isinstance(workspace, bool):
                if 0 <= workspace < self._total:
                    return workspace
        return 0

    def _delete_event(self, *_args):
        self.response(Gtk.ResponseType.CLOSE)
        return True

    def _destroyed_signal(self, *_args):
        self._destroyed = True
        self._window_destroyed = True
        self._drop_capture()
        if self._poll_id is not None:
            GLib.source_remove(self._poll_id)
            self._poll_id = None

    def shut_down(self):
        self._destroyed = True
        self._drop_capture()
        if self._poll_id is not None:
            GLib.source_remove(self._poll_id)
            self._poll_id = None
        if not self._window_destroyed:
            self.destroy()

    def _drop_capture(self):
        """Discard a pending worker result; the thread may finish, its answer is ignored."""
        self._capture_generation += 1
        self._capturing = False
        self._capture_workspace = None

    def _poll(self):
        if self._destroyed:
            return False
        self._update_actions()
        return True

    # -------------------------------------------------------------- app catalogue

    def _load_apps(self):
        rows = []
        try:
            rows = list(self.backend.apps() or [])
        except Exception as exc:  # the chooser still works for saved assignments
            self._apps_error = str(exc)
        for row in rows:
            if not isinstance(row, (tuple, list)) or len(row) < 3:
                continue
            app_id, name, startup_class = row[0], row[1], row[2]
            if not isinstance(app_id, str) or not app_id or app_id in self._app_meta:
                continue
            localized = name if isinstance(name, str) and name else app_id
            wm_class = startup_class if isinstance(startup_class, str) else ""
            self._app_meta[app_id] = (localized, wm_class, True)
            self._app_order.append(app_id)
        for slots in self._recipes.values():
            for slot in slots:
                if slot.app not in self._app_meta:
                    self._app_meta[slot.app] = (slot.app, slot.wm_class, False)
                    self._app_order.append(slot.app)

    def populate_app_combo(self, combo, query="", pinned=None):
        combo.remove_all()
        combo.append(NO_APP, _("No application"))
        matches = _ordered_apps(self._app_meta, self._app_order, query)
        found = bool(matches)
        if pinned and pinned != NO_APP and pinned not in matches:
            matches.insert(0, pinned)
        for app_id in matches:
            combo.append(app_id, _app_combo_label(self._app_meta, app_id))
        if query.strip() and not found:
            combo.append(NO_MATCH, _("No matching applications"))

    def _page_app_id(self, page):
        """The application the editor is pinned to, independent of a filtered chooser."""
        if page.draft_app is not None:
            return page.draft_app
        slot = self._find_slot(page, page.selected) if page.selected is not None else None
        return slot.app if slot is not None else NO_APP

    def _select_app(self, page, app_id):
        """Redraw the chooser for the active query without reporting a change."""
        active = app_id or NO_APP
        previous = page.updating
        page.updating = True
        try:
            self.populate_app_combo(page.app_combo, page.app_search.get_text(), active)
            page.app_combo.set_active_id(active)
        finally:
            page.updating = previous

    def refresh_app_combo(self, page):
        """Re-filter the chooser while keeping the assignment or draft selection."""
        self._select_app(page, self._page_app_id(page))

    def choose_app_suggestion(self, page, app_id):
        """Assign a suggestion through the chooser's own changed-signal path."""
        if not app_id or app_id in (NO_APP, NO_MATCH) or app_id not in self._app_meta:
            return
        page.app_combo.set_active_id(app_id)
        page.app_search.set_text("")
        page.hide_app_suggestions()

    # ------------------------------------------------------------------- pages

    def _page_for_workspace(self, workspace):
        for page in self._pages:
            if page.workspace == workspace:
                return page
        return None

    def _current_page(self):
        index = self.notebook.get_current_page()
        if 0 <= index < len(self._pages):
            return self._pages[index]
        return None

    def _page_switched(self, _notebook, _widget, _index):
        if self._capturing:
            self._drop_capture()
        self._update_actions()

    def _current_workspace(self):
        try:
            return self.backend.current()
        except Exception:
            return None

    def _update_tab_labels(self, current):
        """Show each tab's number, non-zero assignment count and a separate current badge."""
        for page in self._pages:
            label = page.tab_label
            number = page.workspace + 1
            count = len(self._recipes.get(page.workspace, []))
            active = current is not None and current == page.workspace
            text = _("Workspace {}").format(number)
            if active:
                tooltip = _(
                    "Workspace {}: assigned applications: {}. "
                    "This is the active Cinnamon workspace."
                ).format(number, count)
            else:
                tooltip = _(
                    "Workspace {}: assigned applications: {}. "
                    "This is not the active Cinnamon workspace."
                ).format(number, count)
            if label.get_text() != text:
                label.set_text(text)
            if label.get_tooltip_text() != tooltip:
                label.set_tooltip_text(tooltip)
            count_label = page.tab_count_label
            count_text = str(count) if count else ""
            if count_label.get_text() != count_text:
                count_label.set_text(count_text)
            count_label.set_visible(count > 0)
            now_label = page.tab_now_label
            now_label.set_visible(active)
            context = now_label.get_style_context()
            if active:
                context.add_class("workspace-current-tag")
            else:
                context.remove_class("workspace-current-tag")

    def rebuild_page(self, page, keep_selection=True):
        """Re-read the outputs and redraw one workspace tab."""
        page.updating = True
        try:
            page.output_error = None
            try:
                outputs = self.backend.outputs(page.workspace)
                if not isinstance(outputs, dict):
                    raise ValueError(_("Monitors must be a mapping."))
            except Exception as exc:
                outputs = {}
                page.output_error = _("Monitors could not be read: {}").format(exc)

            page.outputs = outputs
            names = [name for name in outputs if isinstance(name, str)]
            if page.output not in names:
                page.draft_app = None
                page.output = names[0] if names else None

            combo = page.output_combo
            combo.remove_all()
            for name in names:
                combo.append_text(name)
            if page.output is not None:
                combo.set_active(names.index(page.output))
            combo.set_sensitive(bool(names))

            page.zones = dict(outputs.get(page.output, {})) if page.output is not None else {}
            if not keep_selection or page.selected not in page.zones:
                page.selected = None
            if page.selected is None:
                page.draft_app = None

            page.zone_combo.remove_all()
            for zone in page.zones:
                page.zone_combo.append_text(str(zone))
            page.zone_combo.set_sensitive(bool(page.zones))
            if page.selected is not None:
                page.zone_combo.set_active(list(page.zones).index(page.selected))
            else:
                page.zone_combo.set_active(-1)
            page.canvas.set_selected(page.selected)
        finally:
            page.updating = False

        self.refresh_preview(page)
        self._update_editor(page)
        self._update_actions()

    def change_output(self, page, output):
        page.output = output if output in page.outputs else None
        page.zones = dict(page.outputs.get(page.output, {})) if page.output is not None else {}
        page.selected = None
        page.draft_app = None
        page.updating = True
        try:
            page.zone_combo.remove_all()
            for zone in page.zones:
                page.zone_combo.append_text(str(zone))
            page.zone_combo.set_sensitive(bool(page.zones))
            page.zone_combo.set_active(-1)
        finally:
            page.updating = False
        page.canvas.set_selected(None)
        self.refresh_preview(page)
        self._update_editor(page)
        self._update_actions()

    def select_zone(self, page, zone):
        if zone not in page.zones:
            zone = None
        if page.selected == zone:
            self._update_editor(page)
            return
        page.selected = zone
        page.draft_app = None
        page.updating = True
        try:
            if zone is None:
                page.zone_combo.set_active(-1)
            else:
                page.zone_combo.set_active(list(page.zones).index(zone))
        finally:
            page.updating = False
        page.canvas.set_selected(zone)
        self._update_editor(page)
        self._update_actions()

    def activate_slot(self, page, slot):
        """Select an assignment row: switch to its output and zone when still present."""
        output = None
        for name, zones in page.outputs.items():
            if name.casefold() == slot.output.casefold() and slot.zone in zones:
                output = name
                break
        if output is None:
            return
        if page.output != output:
            page.output = output
            page.zones = dict(page.outputs.get(output, {}))
            page.selected = None
            page.draft_app = None
            page.updating = True
            try:
                page.output_combo.set_active(list(page.outputs).index(output))
                page.zone_combo.remove_all()
                for zone in page.zones:
                    page.zone_combo.append_text(str(zone))
                page.zone_combo.set_sensitive(bool(page.zones))
            finally:
                page.updating = False
            page.canvas.set_selected(None)
            self.refresh_preview(page)
        self.select_zone(page, slot.zone)

    # ---------------------------------------------------------------- preview

    def refresh_preview(self, page):
        """Ask the core for one status per saved slot; never changes backend state."""
        slots = list(self._recipes.get(page.workspace, []))
        statuses = []
        try:
            statuses = list(self.backend.preview(page.workspace, slots))
            page.preview_error = None
        except Exception as exc:
            page.preview_error = _("Preview unavailable: {}").format(exc)

        page.status_by_slot = {}
        for index, slot in enumerate(slots):
            code = statuses[index] if index < len(statuses) and isinstance(statuses[index], str) else ""
            page.status_by_slot[(slot.output.casefold(), slot.zone)] = code

        page.zone_status = {}
        labels = {}
        for slot in slots:
            key = (slot.output.casefold(), slot.zone)
            if page.output is not None and slot.output.casefold() == page.output.casefold() \
                    and slot.zone in page.zones:
                page.zone_status[slot.zone] = page.status_by_slot.get(key, "")
                labels[slot.zone] = _app_name(self._app_meta, slot.app)

        page.canvas.set_data(page.zones, labels, page.zone_status, page.selected)
        self._rebuild_assignments(page)
        self._update_editor(page)
        self._refresh_notice(page)

    def _refresh_notice(self, page):
        messages = []
        if page.save_error:
            messages.append(page.save_error)
        if page.output_error:
            messages.append(page.output_error)
        elif page.output is None:
            messages.append(_("No monitors are available for this workspace."))
        elif not page.zones:
            messages.append(_("This monitor has no zones for this workspace."))
        if page.preview_error:
            messages.append(page.preview_error)
        if self._apps_error and not self._app_order:
            messages.append(_("Applications could not be listed: {}").format(self._apps_error))
        page.set_notice(" ".join(messages))

    def _rebuild_assignments(self, page):
        for row in list(page.assignments.get_children()):
            page.assignments.remove(row)
        page.row_slots = {}
        slots = list(self._recipes.get(page.workspace, []))
        if not slots:
            row = Gtk.ListBoxRow()
            row.set_activatable(False)
            label = _label(_("No applications are assigned in this workspace."), dim=True)
            label.set_margin_start(6)
            label.set_margin_end(6)
            label.set_margin_top(4)
            label.set_margin_bottom(4)
            row.add(label)
            page.assignments.add(row)
            page.assignments.show_all()
            return

        for slot in slots:
            available = page.target_available(slot)
            row = Gtk.ListBoxRow()
            row.set_activatable(available)
            holder = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            holder.set_border_width(4)
            key = _label("{} / {}".format(slot.output, slot.zone))
            key.set_width_chars(20)
            holder.pack_start(key, False, False, 0)
            app = _label(_app_name(self._app_meta, slot.app))
            app.set_hexpand(True)
            if slot.title:
                app.set_tooltip_text(_("Window title contains: {}").format(slot.title))
            holder.pack_start(app, True, True, 0)
            code = page.status_by_slot.get((slot.output.casefold(), slot.zone), "")
            text = _status_text(code)
            if not available:
                text = _("Unavailable: {}").format(text)
            status = _label(text, dim=not available)
            status.set_width_chars(28)
            holder.pack_start(status, False, False, 0)
            clear = Gtk.Button(label=_("Clear"))
            clear.set_name("workspace-start-clear-assignment")
            clear.connect("clicked", lambda _button, target=slot: self.clear_slot(page, target))
            holder.pack_start(clear, False, False, 0)
            row.add(holder)
            page.assignments.add(row)
            page.row_slots[row] = slot if available else None
        page.assignments.show_all()

    # ---------------------------------------------------------------- editor

    def _find_slot(self, page, zone):
        if page.output is None:
            return None
        for slot in self._recipes.get(page.workspace, []):
            if slot.output.casefold() == page.output.casefold() and slot.zone == zone:
                return slot
        return None

    def _replace_slot(self, page, slot):
        slots = self._recipes.setdefault(page.workspace, [])
        for index, old in enumerate(slots):
            if old.output.casefold() == slot.output.casefold() and old.zone == slot.zone:
                slots[index] = slot
                break
        else:
            slots.append(slot)

    def _remove_slot(self, page, slot):
        slots = self._recipes.get(page.workspace, [])
        remaining = [
            old for old in slots
            if not (old.output.casefold() == slot.output.casefold() and old.zone == slot.zone)
        ]
        if remaining:
            self._recipes[page.workspace] = remaining
        else:
            self._recipes.pop(page.workspace, None)

    def _update_editor(self, page):
        drafting = page.draft_app is not None
        page.class_row.set_visible(drafting)
        if not drafting and page.class_entry.get_text():
            page.class_entry.set_text("")
        if page.selected is None:
            page.editor.hide()
            page.zone_status_label.set_text(_("Select a zone to edit its application."))
            return

        slot = self._find_slot(page, page.selected)
        code = page.zone_status.get(page.selected, "")
        if slot is not None:
            page.zone_status_label.set_text(
                _("Zone {}: {}").format(page.selected, _status_text(code))
            )
        else:
            page.zone_status_label.set_text(
                _("Zone {}: no application assigned").format(page.selected)
            )

        page.editor.show()
        for child in page.editor.get_children():
            child.show_all()

        page.updating = True
        try:
            app_id = page.draft_app if drafting else (slot.app if slot is not None else None)
            self._select_app(page, app_id)

            title = slot.title if slot is not None and not drafting else ""
            if page.title_entry.get_text() != title:
                page.title_entry.set_text(title)
            resource = slot.resource if slot is not None and not drafting else ""
            if page.resource_entry.get_text() != resource:
                page.resource_entry.set_text(resource)
        finally:
            page.updating = False

        page.title_entry.set_sensitive(slot is not None and not drafting)
        page.resource_entry.set_sensitive(slot is not None and not drafting)
        page.use_window_btn.set_sensitive(slot is not None or drafting)
        page.clear_btn.set_sensitive(slot is not None or drafting)
        page.clear_btn.set_label(_("Cancel application selection") if drafting else _("Clear assignment"))
        if drafting:
            page.editor_note.set_text(
                _("Enter a window class for this application or copy it from an open window.")
            )
        elif slot is not None and slot.title:
            page.editor_note.set_text(
                _("Only windows whose title contains this text may be reused.")
            )
        elif slot is not None:
            page.editor_note.set_text(
                _("Without a title filter any matching window of this class may be reused.")
            )
        else:
            page.editor_note.set_text(_("Choose an application to assign this zone."))

    def _after_change(self, page):
        self._update_dirty()
        self.refresh_preview(page)
        self._update_actions()

    def _update_dirty(self):
        self._dirty = self._recipes != self._saved

    def application_changed(self, page):
        if page.selected is None:
            return
        app_id = page.app_combo.get_active_id()
        if app_id == NO_MATCH:
            self.refresh_app_combo(page)
            return
        if not app_id or app_id == NO_APP:
            self._remove_selected(page)
            return
        entry = self._app_meta.get(app_id)
        if entry is None:
            return
        _name, startup_class, _installed = entry
        slot = self._find_slot(page, page.selected)
        if slot is not None and slot.app == app_id:
            page.draft_app = None
            self._update_editor(page)
            self._update_actions()
            return
        startup_class = startup_class.strip()
        if startup_class and len(startup_class) <= MAX_FIELD:
            page.draft_app = None
            self._replace_slot(
                page,
                workspace_start.Slot(
                    page.output, page.selected, app_id, startup_class.strip(), "",
                ),
            )
            self._after_change(page)
        else:
            if page.draft_app != app_id:
                page.class_entry.set_text("")
            page.draft_app = app_id
            self._update_editor(page)
            self._update_actions()

    def apply_manual_class(self, page):
        if page.selected is None or page.draft_app is None:
            return
        wm_class = page.class_entry.get_text().strip()
        if wm_class:
            self._confirm_class(page, page.draft_app, wm_class)

    def details_changed(self, page):
        if page.selected is None or page.draft_app is not None:
            return
        slot = self._find_slot(page, page.selected)
        if slot is None:
            return
        title = page.title_entry.get_text()
        resource = page.resource_entry.get_text()
        if title == slot.title and resource == slot.resource:
            return
        self._replace_slot(page, replace(slot, title=title, resource=resource))
        self._after_change(page)

    def clear_selected(self, page):
        self._remove_selected(page)

    def _remove_selected(self, page):
        if page.selected is None:
            return
        if page.draft_app is not None:
            page.draft_app = None
            self._update_editor(page)
            self._update_actions()
            return
        slot = self._find_slot(page, page.selected)
        if slot is not None:
            self._remove_slot(page, slot)
        self._after_change(page)

    def clear_slot(self, page, slot):
        self._remove_slot(page, slot)
        if page.selected is not None and page.selected == slot.zone \
                and page.output is not None \
                and page.output.casefold() == slot.output.casefold():
            page.draft_app = None
        self._after_change(page)

    def use_open_window(self, page):
        if page.selected is None:
            return
        slot = None if page.draft_app is not None else self._find_slot(page, page.selected)
        app_id = slot.app if slot is not None else page.draft_app
        if not app_id:
            return
        try:
            windows = list(self.backend.open_windows(page.workspace) or [])
        except Exception as exc:
            page.set_notice(_("Open windows could not be read: {}").format(exc))
            return
        windows = [
            window for window in windows
            if isinstance(getattr(window, "wm_class", ""), str)
            and window.wm_class.strip()
        ]
        if not windows:
            page.set_result(_("No open windows with a window class on this workspace."))
            return
        preferred = slot.wm_class if slot is not None else self._app_meta[app_id][1]
        chosen = self._choose_window(windows, preferred)
        if chosen is None:
            return
        wm_class = chosen.wm_class.strip()
        if len(wm_class) > MAX_FIELD:
            page.set_notice(_("The window class is too long for the recipe."))
            return
        self._confirm_class(page, app_id, wm_class, slot)

    def _confirm_class(self, page, app_id, wm_class, slot=None):
        page.draft_app = None
        self._replace_slot(
            page,
            workspace_start.Slot(
                slot.output if slot is not None else page.output,
                page.selected, app_id, wm_class, slot.title if slot is not None else "",
                slot.resource if slot is not None and slot.app == app_id else "",
            ),
        )
        page.set_result("")
        self._after_change(page)

    def _choose_window(self, windows, preferred_class):
        preferred = preferred_class.casefold()
        ordered = sorted(
            windows,
            key=lambda window: (
                0 if window.wm_class.casefold() == preferred else 1,
                str(getattr(window, "title", "") or "").casefold(),
            ),
        )
        dialog = Gtk.Dialog(title=_("Use an open window"), transient_for=self, modal=True)
        dialog.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        use = dialog.add_button(_("Use this window"), Gtk.ResponseType.OK)
        use.get_style_context().add_class("suggested-action")
        dialog.set_default_response(Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(10)
        box.set_spacing(6)
        box.add(_label(
            _("Copy this window's class into the assignment for the chosen application."),
            dim=True, wrap=True,
        ))
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        for window in ordered:
            row = Gtk.ListBoxRow()
            holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            holder.set_border_width(4)
            title = str(getattr(window, "title", "") or "") or _("Untitled window")
            holder.pack_start(_label(title), False, False, 0)
            holder.pack_start(_label(window.wm_class, dim=True), False, False, 0)
            row.add(holder)
            listbox.add(row)
        listbox.set_activate_on_single_click(False)
        listbox.connect("row-activated", lambda *_args: dialog.response(Gtk.ResponseType.OK))
        listbox.select_row(listbox.get_row_at_index(0))
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_size_request(560, 300)
        scroller.add(listbox)
        box.add(scroller)
        dialog.show_all()
        response = dialog.run()
        chosen = listbox.get_selected_row()
        index = chosen.get_index() if chosen is not None else -1
        dialog.destroy()
        if response != Gtk.ResponseType.OK or index < 0:
            return None
        return ordered[index]

    # ------------------------------------------------------------------- save

    def save(self):
        if not self._dirty:
            return True
        page = self._current_page()
        try:
            self.backend.save(
                {workspace: list(slots) for workspace, slots in self._recipes.items()}
            )
        except Exception as exc:
            message = _("Could not save the workspace recipe: {}").format(exc)
            if page is not None:
                page.set_notice(message, error=message)
                self._refresh_notice(page)
            self._update_actions()
            return False
        self._saved = {workspace: list(slots) for workspace, slots in self._recipes.items()}
        if page is not None:
            page.save_error = None
            self._refresh_notice(page)
        self._update_dirty()
        self._update_actions()
        return True

    # --------------------------------------------------------------- remember

    def remember_desk(self):
        """Capture the active desk in a worker; the answer only proposes draft rows."""
        page = self._current_page()
        if page is None or self._running or self._capturing:
            return
        current = self._current_workspace()
        if current is None or current != page.workspace:
            page.set_result(_("Remember this desk works on the active workspace only."))
            self._update_actions()
            return

        self._capturing = True
        self._capture_generation += 1
        self._capture_workspace = page.workspace
        generation = self._capture_generation
        workspace = page.workspace
        page.set_result(_("Reading the windows on this desk…"))
        self._update_actions()

        def work():
            try:
                slots, skipped = self.backend.capture(workspace)
                slots = tuple(slots)
                skipped = int(skipped)
            except Exception as exc:
                GLib.idle_add(
                    self._capture_failed, page, generation, workspace, str(exc),
                )
                return
            GLib.idle_add(
                self._capture_done, page, generation, workspace, slots, skipped,
            )

        threading.Thread(target=work, daemon=True).start()

    def _take_capture(self, page, generation, workspace):
        """Clear the pending marker and report whether this answer is still wanted."""
        if self._destroyed or generation != self._capture_generation:
            return False
        self._capturing = False
        self._capture_workspace = None
        if self._running or self._current_page() is not page:
            self._update_actions()
            return False
        if self._current_workspace() != workspace:
            self._update_actions()
            return False
        return True

    def _capture_still_current(self, page, generation, workspace):
        """True while this capture's page, desk and generation are all still live."""
        if self._destroyed or generation != self._capture_generation:
            return False
        if self._running or self._current_page() is not page:
            return False
        return self._current_workspace() == workspace

    def _capture_failed(self, page, generation, workspace, error):
        if not self._take_capture(page, generation, workspace):
            return False
        if error:
            page.set_result(
                _("Remember this desk could not read the windows: {}").format(error)
            )
        else:
            page.set_result(_("Remember this desk could not read the windows."))
        self._update_actions()
        return False

    def _note_captured_apps(self, slots):
        """Keep a captured application selectable even if the catalogue raced it."""
        for slot in slots:
            if slot.app not in self._app_meta:
                self._app_meta[slot.app] = (slot.app, slot.wm_class, True)
                self._app_order.append(slot.app)

    def _capture_proposals(self, workspace, slots):
        """Split captured slots into new targets and ones an existing row already owns."""
        existing = {
            (slot.output.casefold(), slot.zone)
            for slot in self._recipes.get(workspace, [])
        }
        proposals = []
        kept = 0
        for slot in slots:
            key = (slot.output.casefold(), slot.zone)
            if key in existing:
                kept += 1
                continue
            existing.add(key)
            proposals.append(slot)
        return proposals, kept

    def _capture_done(self, page, generation, workspace, slots, skipped):
        if not self._take_capture(page, generation, workspace):
            return False
        self._note_captured_apps(slots)
        proposals, kept = self._capture_proposals(workspace, slots)
        if not proposals:
            if slots:
                page.set_result(
                    _("No new assignments: every captured window already has one. "
                      "Skipped windows: {}.").format(skipped)
                )
            else:
                page.set_result(
                    _("No matching windows were found on this desk. "
                      "Skipped windows: {}.").format(skipped)
                )
            self._update_actions()
            return False

        if not self._show_capture_preview(proposals, skipped, kept):
            page.set_result("")
            self._update_actions()
            return False
        if not self._capture_still_current(page, generation, workspace):
            page.set_result(
                _("Remember this desk was cancelled: the active workspace changed.")
            )
            self._update_actions()
            return False
        added = self._apply_captured(page, proposals)
        if added:
            page.set_result(
                _("Remembered {} assignment(s) in the draft. Save to keep them.").format(added)
            )
        else:
            page.set_result(_("No new assignments were added."))
        self._update_actions()
        return False

    def _show_capture_preview(self, proposals, skipped, kept):
        """Return True only when the person accepts the proposed rows."""
        dialog = _CapturePreviewDialog(
            self, proposals, skipped, kept, self._app_meta,
        )
        try:
            response = dialog.run()
        finally:
            dialog.destroy()
        return response == Gtk.ResponseType.OK

    def _apply_captured(self, page, slots):
        """Merge accepted rows into the unsaved draft, never replacing an assignment."""
        existing = {
            (slot.output.casefold(), slot.zone)
            for slot in self._recipes.get(page.workspace, [])
        }
        added = []
        for slot in slots:
            key = (slot.output.casefold(), slot.zone)
            if key in existing:
                continue
            existing.add(key)
            added.append(slot)
        if not added:
            return 0
        self._recipes.setdefault(page.workspace, []).extend(added)
        self._after_change(page)
        return len(added)

    # -------------------------------------------------------------- run action

    def start(self, *, restore):
        if self._running or self._dirty:
            return
        page = self._current_page()
        if page is None:
            return
        if page.draft_app is not None:
            return
        if self._current_workspace() != page.workspace:
            page.set_result(_("Switch to this workspace before starting it."))
            return
        if not self._recipes.get(page.workspace):
            page.set_result(_("Assign at least one application first."))
            return

        self._running = True
        self._generation += 1
        generation = self._generation
        slots = list(self._saved.get(page.workspace, []))
        page.set_result(_("Restoring the saved recipe…") if restore else _("Starting the saved recipe…"))
        self._update_actions()

        def done(statuses, error):
            self._start_done(page, generation, slots, statuses, error)

        try:
            self.backend.start(page.workspace, done, restore=restore)
        except Exception as exc:
            self._running = False
            page.set_result(_("Workspace startup could not run: {}").format(exc))
            self._update_actions()

    def _start_done(self, page, generation, slots, statuses, error):
        if self._destroyed or generation != self._generation:
            return
        self._running = False
        results = statuses if isinstance(statuses, (list, tuple)) else ()
        values = [results[i] if i < len(results) else "" for i in range(len(slots))]
        record = {"slots": slots, "values": values}
        self._last_run[page.workspace] = record
        # Refresh the page first so no-target hints diagnose the current snapshot.
        self.rebuild_page(page)
        self._render_run(page, record, error)
        self._update_actions()

    # --------------------------------------------------------------- last run

    @staticmethod
    def _run_summary(values):
        placed, kept, attention = workspace_start.result_counts(values)
        return _(
            "Last run: {0} placed, {1} already open, {2} need attention."
        ).format(placed, kept, attention)

    def _render_run(self, page, record, error=None):
        """Show the compact run counts and one local reason per affected slot."""
        for child in list(page.last_run.get_children()):
            page.last_run.remove(child)
        page.retry_buttons = {}
        if record is None:
            page.set_result(str(error) if error else "")
            page.last_run.set_visible(False)
            return
        slots, values = record["slots"], record["values"]
        summary = self._run_summary(values)
        if error:
            summary = "{} {}".format(summary, str(error))
        page.set_result(summary)
        attention = _attention_text(values)
        if attention:
            attention_label = _label(attention, wrap=True)
            attention_label.set_name("workspace-start-attention")
            page.last_run.pack_start(attention_label, False, False, 0)
            attention_label.show_all()
        affected = 0
        for index, slot in enumerate(slots):
            code = values[index] if index < len(values) else ""
            if code in ("placed", "existing"):
                continue
            affected += 1
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            label = _label(
                "{} / {}: {}".format(slot.output, slot.zone, _status_text(code)), wrap=True
            )
            label.set_hexpand(True)
            row.pack_start(label, True, True, 0)
            hint_key = workspace_start.remediation_key(code)
            if code == "no-target" and not page.output_error:
                diagnosis = workspace_start.target_diagnosis(slot, page.outputs)
                state = diagnosis.get("state") if isinstance(diagnosis, dict) else None
                if state in ("missing-monitor", "missing-zone"):
                    hint_key = state
            hint_text = _next_action_text(hint_key)
            if hint_text is not None:
                hint_label = _label(hint_text, wrap=True)
                hint_label.set_name("workspace-start-next-action")
                row.pack_start(hint_label, True, True, 0)
                hint_label.show_all()
            if code in workspace_start.RETRYABLE:
                button = Gtk.Button(label=_("Retry placement"))
                button.set_name("workspace-start-retry")
                button.connect(
                    "clicked", lambda _button, target=slot: self._retry_slot(page, target)
                )
                row.pack_start(button, False, False, 0)
                page.retry_buttons[button] = slot
            page.last_run.pack_start(row, False, False, 0)
            row.show_all()
        page.last_run.set_visible(bool(affected))

    def _retry_ready(self, page, slot, current):
        if self._destroyed or self._running or self._dirty or self._retrying is not None:
            return False
        if page.draft_app is not None or current != page.workspace:
            return False
        record = self._last_run.get(page.workspace)
        if record is None or self._recipes.get(page.workspace, []) != record["slots"]:
            return False
        try:
            index = record["slots"].index(slot)
        except ValueError:
            return False
        code = record["values"][index] if index < len(record["values"]) else ""
        return code in workspace_start.RETRYABLE

    def _update_retry_buttons(self, current):
        for page in self._pages:
            for button, slot in page.retry_buttons.items():
                button.set_sensitive(self._retry_ready(page, slot, current))

    def _retry_slot(self, page, slot):
        current = self._current_workspace()
        if not self._retry_ready(page, slot, current):
            self._update_retry_buttons(current)
            return
        self._retry_generation += 1
        generation = self._retry_generation
        self._retrying = (page.workspace, slot)
        self._running = True
        self._update_actions()

        def done(code, error):
            self._retry_done(page, generation, slot, code, error)

        try:
            self.backend.retry(page.workspace, slot, done)
        except Exception as exc:
            self._retry_done(page, generation, slot, "place-failed", str(exc))

    def _retry_done(self, page, generation, slot, code, error):
        if (self._destroyed or generation != self._retry_generation
                or self._retrying != (page.workspace, slot)):
            return
        self._running = False
        self._retrying = None
        record = self._last_run.get(page.workspace)
        if record is not None:
            try:
                index = record["slots"].index(slot)
            except ValueError:
                index = None
            if index is not None:
                values = list(record["values"])
                values[index] = code if isinstance(code, str) and code else "place-failed"
                record["values"] = values
        self._render_run(page, record, error)
        self._update_actions()

    # -------------------------------------------------------------- actions UI

    def _update_actions(self):
        page = self._current_page()
        current = self._current_workspace()
        if self._capturing and current != self._capture_workspace:
            self._drop_capture()
        dirty = self._dirty
        self.save_btn.set_sensitive(dirty and not self._running)
        self.dirty_label.set_text(
            _("Unsaved changes") if dirty else _("All changes saved")
        )
        self._update_tab_labels(current)
        active = page is not None and current is not None and current == page.workspace
        has_slots = bool(page is not None and self._recipes.get(page.workspace))
        pending = page is not None and page.draft_app is not None
        enabled = bool(
            active and not dirty and has_slots and not self._running
            and not self._capturing and not pending
        )
        self.run_btn.set_sensitive(enabled)
        self.restore_btn.set_sensitive(enabled)
        self.remember_btn.set_sensitive(
            bool(active and not self._running and not self._capturing)
        )
        if self._running:
            hint = _("Workspace startup is running…")
        elif self._capturing:
            hint = _("Reading the windows on this desk…")
        elif not active:
            hint = _("Start and Restore work on the active workspace only.")
        elif pending:
            hint = _("Apply the window class or cancel this selection first.")
        elif dirty:
            hint = _("Save the recipe before starting or restoring.")
        elif not has_slots:
            hint = _("Assign at least one application first.")
        else:
            hint = _("Start opens what is missing; Restore also moves matched open windows.")
        self.hint_label.set_text(hint)
        self._update_retry_buttons(current)

    # ---------------------------------------------------------------- closing

    def confirm_close(self):
        """True when closing may proceed; Save may fail and keep the dialog open."""
        if self._capturing:
            self._drop_capture()
            self._update_actions()
        if not self._dirty:
            return True
        answer = self._ask_unsaved()
        if answer == ANSWER_DISCARD:
            return True
        if answer == ANSWER_SAVE:
            return self.save()
        return False

    def _ask_unsaved(self):
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True, buttons=Gtk.ButtonsType.NONE,
            message_type=Gtk.MessageType.WARNING,
            text=_("Save the workspace recipe before closing?"),
        )
        dialog.format_secondary_text(_("Unsaved changes will be lost."))
        dialog.add_button(_("Cancel"), ANSWER_CANCEL)
        dialog.add_button(_("Discard"), ANSWER_DISCARD)
        save = dialog.add_button(_("Save"), ANSWER_SAVE)
        save.get_style_context().add_class("suggested-action")
        dialog.set_default_response(ANSWER_CANCEL)
        answer = dialog.run()
        dialog.destroy()
        return answer


def show(parent, backend, count, current, initial_workspace=None):
    """Show a GTK dialog using a zero-based number of current workspace and count.
    ``initial_workspace`` only chooses the opened tab (the editor's selected layout);
    Start and Restore still read ``current()`` and act on the active workspace alone.
    Backend methods: load(), save(recipes), outputs(workspace) (dict[output, dict[zone, (x,y,w,h)]]),
    apps() (sorted list of (desktop ID, localized name, StartupWMClass)),
    open_windows(workspace) (list[Window]), preview(workspace, slots) (list of status codes),
    capture(workspace) (tuple of recipe Slots and skipped window count; read-only),
    start(workspace, on_done, restore=False) (non-blocking, uses saved recipe; completion on GTK thread
    calls on_done(list of status codes, error string or None)), current() (int or None).
    """
    try:
        dialog = _WorkspaceStartDialog(
            parent, backend, count, current, initial_workspace=initial_workspace
        )
    except Exception as exc:
        error = Gtk.MessageDialog(
            transient_for=parent, modal=True, buttons=Gtk.ButtonsType.CLOSE,
            message_type=Gtk.MessageType.ERROR,
            text=_("Workspace recipes could not be read."),
        )
        error.format_secondary_text(str(exc))
        error.run()
        error.destroy()
        return None

    dialog.show_all()
    try:
        while True:
            response = dialog.run()
            if response in (Gtk.ResponseType.CLOSE, Gtk.ResponseType.DELETE_EVENT):
                if dialog.confirm_close():
                    break
            else:
                break
    finally:
        dialog.shut_down()
    return dialog
