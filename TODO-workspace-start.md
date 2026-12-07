# Workspace startup: first manual release

- [x] Tabs for live X11 workspaces; show monitor and proportional zone preview with app assignment.
- [x] Pick an installed desktop app, or copy the title/class from an open window after choosing the app.
- [x] Save recipes separately; preview never changes state. Start and Restore only on the active workspace.
- [x] Start fulfills missing slots without taking existing windows from other workspaces, reopening a
  confidently matched local window, or rearranging an already open window. Restore is separate.
- [x] One explicit, optional current-workspace hotkey, no default and no live keybinding installation.
- [x] Independent gates: simultaneous launches, slow and foreign window, ambiguous candidates, monitor
  missing, changed workspace, repeat preserving manual geometry, explicit restore, persistence, GTK.
- [x] Verify isolated editor and real X11 fixture where available; never change live config or autostart.

Stage 1 uses the saved effective layout, with its existing profile precedence, and installed desktop
application IDs. No arbitrary executable/command, document or URL arguments, auto-login, or background
window control. An existing off-zone local window stays put until Restore. Multiple slots for one app
may safely reuse independently matched windows (title filters), but never launch that app more than
once in one run; do not guess which of indistinguishable slots gets a shared window.

UI owner (WorkspaceUI): zone_workspace_start_ui.py only. GTK3, compact notebook based on actual
desktop count, choose output, draw proportional zones (zone_menu.thumb_rects may be useful; inspect
its input or implement simple scaling). Draw or caption app names per zone and show edit controls
only for selected zone. Also show saved stale assignments for clearing, show preview status per zone,
explicit Save and dirty state, don't accidentally drop changes or run an unsaved recipe. Use safe
plain labels, keyboard-readable controls, English _() strings. Provide identifiable widget names:
workspace-start-notebook, workspace-start-save, workspace-start-run, workspace-start-restore.
The coordinator wires editor, backend, translations and hotkey separately. Do not edit those.

Core owner (WorkspaceCore): zone_workspace_start.py only. Implement the fixed signatures. Use named
status strings exactly. Save atomic with restrictive perms; versioned JSON; validate types, lengths,
unique (output, zone) per workspace (casefold output; exact zone), well-formed desktop ID with .desktop
and no "/" or control chars, nonblank class; never eval, subprocess or GI here. Ignore unavailable
targets rather than launch. Filter by exact class + optional title substring and strictly equal
workspace. Already used candidates and multiple slots competing for one candidate are ambiguous;
do not move or launch in ambiguous cases. Snapshot global prelaunch XIDs (all workspaces), exclude
them when claiming fresh windows; never manage preexisting windows on other workspaces, even when they
subsequently arrive on current. If two slots for same app need launching mark ambiguous rather than
launch duplicates. Don't re-launch an app already furnishing a different local slot. On backend errors
fail closed. Bound the polling with injectable clock and sleep; recheck workspace before placement.
If multiple compatible new windows appear together, don't guess. Report exactly what was verified.
Both workers may read the stubs, no shell/network/extra agents/live user files.

Mode E timed out waiting for the UI completion event. The candidate was finished and accepted independently; no automatic rerun or installation.
