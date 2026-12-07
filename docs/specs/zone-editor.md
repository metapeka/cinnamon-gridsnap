---
id: zone-editor
type: module-design
status: active
title: "Module: the visual editor zone-editor"
parent: gridsnap-architecture
depends-on: [zone-tiler]
---

_Draft from `importing-a-codebase`: restored from the code, not yet reviewed by the owner._

## Responsibility

`zone-editor.py` is the GTK 3 grid editor: it shows the work area at scale, lets the user draw
zones with the mouse, name them and bind keys, saves `zones.conf`, and launches the tiler or the
hotkey registration.

## Capabilities

- The monitor's work area is drawn at scale, zones in natural fractions; the canvas and the "px"
  line are computed in **physical** X pixels (`workarea` from `zt.monitor_outputs()`), while GTK
  draws in logical ones — fractions are dimensionless, so the picture and the numbers stay right
  above scale 1 (see `zone-units`).
- **One zone set per monitor**, selected by the chip in the header (`eDP-1`, `HDMI-1`): switching
  it loads that monitor's set — its own `[zones:<output>]` or a copy of the shared `[zones]`. The
  chip's tooltip says what is shown ("own `[zones:HDMI-1]` set" / "inherits `[zones]`") and, when
  the active workspace has a profile, which one. A monitor that is not connected is listed as
  "not on screen" and is never deleted.
- The status bar distinguishes the saved desktop grid for the selected output and current
  workspace from unsaved canvas edits. It reports the real source chosen by the tiler:
  monitor profile, workspace profile, or the default set. A missing profile is named when
  it causes a fallback; a disconnected output has no active desktop grid. The indicator
  is read-only and does not restart an already-open overlay.
- The header keeps the common path: the monitor chip, the **Layouts** `Gtk.MenuButton`,
  **Desktop**, **Save** (accented only while the layout is dirty) and a **…** menu. **Layouts** opens a
  `Gtk.Popover` whose notebook has the tabs **Templates**, **Profiles**, **Gallery**, in that
  order. Save is also `Ctrl+S`; the monitor chip is unchanged.
- The **…** menu holds what is left, grouped by what it does: **Theme** (**From the wallpaper…**,
  **Window controls…**, **Reload theme.conf**); **Placement** (**Place the window on another
  monitor…** — monitor → zone, through `apply --monitor <output>`, after saving unsaved edits —
  **Place the active window into the selected zone**); **Shortcuts** (**Apply hotkeys in Cinnamon**).
  The **Workspace profiles…** and **Monitor profiles…** bindings are not duplicated here; they
  live in the **Profiles** tab. **Clear all…** stands behind its own gap, in the danger colour with
  a warning icon, and asks for confirmation first; it is never the row under a pointer that was
  aiming at a harmless item.
- **Desktop → Show the saved desktop grid** runs the picker's passive `--toggle` as before.
  It reads the saved config and does not edit or save the draft. **Edit the draft on the desktop**
  opens a second canvas on the selected connected monitor, using the same zone objects as the
  editor. Dragged zones, selection and undo stay in sync. **Done** or Escape closes this view;
  an unfinished gesture is discarded, while completed ones stay in the draft. A monitor change
  closes the editor overlay. The active edit window is translucent with a compositor, and uses
  an opaque fallback without one. This window is not the passive click-through grid.
- **Templates** is the first tab, a three-column grid of tiles: each tile draws the template's zone
  rectangles (`zone_menu.thumb_rects`) above its name, and "blank slate" is a dashed frame. The
  picture is built from the same `templates()` list that applies the layout, so it cannot drift
  from the result; a choice closes the popover.
- **Profiles** is the second tab. It starts with **Monitor's own set**, the current saved monitor
  set — the file's set for the chip's monitor, the way back from a draft — then one row per
  configured profile: a thumbnail of its default set, the name, one line of totals (**Zones**,
  **Monitor sets**) and one of bindings (**Rules**, **Workspaces**, **Monitors** from
  `[workspaces]`/`[monitors]`). The row the canvas was loaded from carries a ✓ and an accent tint
  until the first edit, and a choice closes the popover. Below the rows the tab holds
  **Workspace profiles…**, **Monitor profiles…**, **Save the current layout as a profile…**,
  and **Delete profile…**. The rows come from `zone_config.profiles_overview`; an unreadable
  profile file stays listed as "— the file cannot be read" instead of disappearing.
- The **Layout gallery** dialog, opened from the **Gallery** tab's link, is the existing browsable
  dialog: each card shows the shape of its layout beside the title and description — the card's
  default set, or its first non-empty monitor set. A chosen card is a tint rather than a filled
  slab: the shape and the description stay on the dialog's surface, and the dialog's primary
  action (**Add to profiles…**) carries the accent; the import, naming and confirmation flow is
  unchanged.
- Dragging a zone and resizing it by an edge or corner; the cursor names the side.
- Snapping within `SNAP_PX = 9` px to the screen edges, to neighbouring zones and to the lines
  `0, 1/4, 1/3, 1/2, 2/3, 3/4, 1`.
  During a drag, the editor highlights only the active edges' snap guides and shows the zone's
  width and height in physical pixels next to the pointer. These hints disappear on release or
  when the monitor changes. A plain click does not mark the layout dirty.
- **Ctrl+Z** undoes one finished move or resize in the current monitor draft. A gesture is one
  undo step, even if the pointer moved many times. Nothing is written to the config file until Save;
  reopening the editor starts with fresh undo history. Text fields keep their own keyboard input.
- The smallest zone is `MIN_SIZE = 0.05`; zones stay inside 0..1.
- All pure geometry — scale, fractions ↔ pixels, snapping, drag/resize, bounds and hit testing —
  lives in `zone_geom.py` without GTK or X; `Canvas` only delegates to it.
- Double click on empty space adds a zone; `Delete`/`Backspace` removes it; the arrows move it,
  `Ctrl`+arrows resize it, the wheel changes its width.
- Templates: 2 columns, 1+2, 2×2, 3 columns, main + stack, blank slate (with ready
  `Super+Alt+N`).
- **The zone list** in the sidebar is the selection surface: an identity dot (`zones[i]`), the
  name and its key. The canvas stays neutral — zones are `fg` at 0.04 with a `border` outline, the
  selected one is `accent` (0.10 fill, 1.8 px outline) — so the colour identifies a zone in the
  list and in the picker, not on every pixel of the grid.
- **The inspector** under the list appears while a zone is selected: Name, a readable Shortcut
  and one muted geometry line. An explicit recording dialog shows which zone the shortcut would
  move the active window into, and confirms the draft binding before recording it. Escape cancels.
  Changing or removing a shortcut updates copies of the named zone in other monitor drafts; a
  combination already taken by another named zone is rejected. This does not run the action or
  install Cinnamon bindings. Saving the draft and installing bindings remain separate actions.
  Without a selection the inspector is replaced by a hint.
- **Workspace profiles…** in the Profiles tab opens a dialog: one row per Cinnamon workspace
  (`_NET_NUMBER_OF_DESKTOPS`, 4 without X), each a profile or "shared set"; only `[workspaces]` is
  written (`zone_config.save_workspace_map`) and re-read into the foreign sections so the next
  `Ctrl+S` does not roll it back; a profile missing on disk is shown as a warning, the mapping is
  not deleted.
- The **Profiles** tab (the list of stored profiles, its thumbnails and counts) is
  described above; choosing a profile loads its zones, rules and exclusions into the canvas as a
  draft, saved with the usual `Ctrl+S`, and does not touch the running session by itself.
  **Monitor's own set** puts the file's set back and drops the unsaved edits of that monitor.
- A zone name is sanitized (`[^0-9A-Za-zА-Яа-я_.-]+ → '-'`) and must stay unique.
- Saving (`Ctrl+S` or the button) writes the canonical `zones.conf` with a header
  comment; foreign sections (`[rules]`, `[daemon]`, …) are carried over **verbatim**, with their
  comments and key case (`[rules]` before `[keys]`, `[daemon]` and the rest after).
- If a `[rules]` rule points at a missing zone, the file is **not saved** and the reason appears
  in the status bar.
- **Apply hotkeys in Cinnamon** saves the file and runs `setup-hotkeys.py`; **Place the active
  window into the selected zone** saves and runs `zone-tiler.py apply <zone> --verify`.
- The status bar is one line: the last event, or whose set is on the canvas. The long workspace
  note lives in the monitor chip's tooltip instead of the status prose.
- `--shot FILE.png` — an offscreen snapshot of the interface without showing the window.

## Bounds

- UI only: the editor does not lay out windows or register keys itself — it delegates to
  `zone-tiler.py` / `setup-hotkeys.py` and to the imported tiler module (`Grid`, `monitors`,
  `fractions`).
- It works on one active `zones.conf`; profiles go through `zone_config` (directory, read/write):
  the editor loads the chosen profile into the canvas as a draft but does not store profiles
  itself. The **Profiles** tab also binds a profile to a monitor through `[monitors]`
  (`zone_config.save_monitor_map`); a profile still holds the sets of all monitors.
- What to write on save is decided by the pure function `zone_geom.save_plan`: a
  `[zones:<output>]` section is written when the monitor's set differs from the shared one or was
  edited explicitly; a section whose set matches the shared one with no edits is removed — but
  only for a monitor that is on screen. A disconnected output is never removed. Zones that repeat
  a name lose their key binding: `[keys]` is one per file.
- The `[keys]` section is one per file, so `zone_config.save_zone_sets` writes all sets in one pass
  and does not duplicate names in `[keys]` (a repeated name broke reading: `ConfigParser` raises on
  a repeated option).
- Geometry is not duplicated: the maths lives in the pure `zone_geom.py`, covered by unit tests
  without X (`tests/test_zone_geom.py`).
- Requires GTK 3 and a display; `--shot` exists for an offscreen check.
