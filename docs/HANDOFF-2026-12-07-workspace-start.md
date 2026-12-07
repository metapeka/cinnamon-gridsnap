# Workspace startup: manual recipes

Open **Desktop → Workspace startup…** in the zone editor. The tabs correspond to the
current X11 workspace numbers. Select a monitor and a zone from the **saved** effective
layout, choose an installed application, and set its exact X11 window class. When the
desktop entry provides StartupWMClass, the editor can use it. An already open window
can supply the class; a title filter is optional and entered separately. If the launcher
does not declare a class, type the exact X11 class and confirm it with **Apply window
class** or Enter. A pending change can be abandoned without deleting the previous assignment.
Save the recipe, not the grid.

Each tab shows the number of assignments, including edits not yet saved. The active
Cinnamon workspace is marked independently of the tab being previewed.

**Start** is for the active tab. It leaves matching local windows where you last put them
and opens missing apps. It never takes existing windows from other workspaces. **Restore**
also places confidently matched windows on this workspace. Neither action keeps watching
after the run. Unavailable monitors/zones and ambiguous matches are reported per assignment.
If a single-instance app reuses another workspace's window instead of opening a new one,
GridSnap does not move it; open a local window separately if you need one. A class and title
filter are matching hints, not an app-specific document/session restore.

To bind a key, add this section to your GridSnap zones.conf, pick a free combination,
and inspect the plan with `setup-hotkeys.py --list` before you explicitly install the
shortcuts. There is **no default key**:

```ini
[workspace-start]
key = <Super><Alt>b
```

The key starts the saved recipe for the current workspace and presents a placement report.
The recipe sidecar beside `zones.conf` is `zones.workspace-start.json`. Workspace numbers
are positional, not symbolic identities; reordering workspaces means checking their recipes.
No login autostart, app document arguments, Wayland support or automatic window tracking
is part of this patch.

The last result shows counts and per-zone reasons. **Retry placement** is available
only for selected placement failures. It checks the saved assignment again and can
move only one already open, unambiguous window on the active workspace. A missing
window is reported rather than starting the application again; successful rows stay put.

A headless test covers the recipe and planner with a fake clock. The integration smoke uses
private Xvfb, Muffin, a private session bus, a temporary config, and purpose-built desktop
entries. Do not use the live desktop as a test fixture.
