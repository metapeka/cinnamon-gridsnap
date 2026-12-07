# GridSnap X11 roadmap candidate

This is a trial candidate, not the installed copy. Do not edit the live config
or register shortcuts to try it without a rollback plan. Run the candidate
from a separate checkout; copy the layout and its workspace-start sidecar
first. Keep the old code and config together. New resource entries require the
new version: do not open and resave that sidecar in older releases.

- **Terminal placement:** positions retain pixel verification; width and height
  may follow the resize increments advertised by the application.
- **Resources:** after choosing an app in Workspace startup, enter an absolute
  path to a file/directory or a credential-free HTTP(S) URL. Use the optional
  window-title filter to identify the newly opened resource. The app itself
  must advertise support. No shell or default handlers. One new window per
  app is the safe default: a reused window is not reassigned on a guess.
- **Shortcut overview:** More → Shortcuts → Overview of saved shortcuts. It
  does not write the draft or settings. It is not a system-wide conflict
  detector. In this candidate, `setup-hotkeys.py --list` is also read-only.

## Enable one workspace at login (optional)

Save a working manual recipe and test Start first. Set one Cinnamon workspace
number (1 is the first) in the same layout file:

```ini
[workspace-start]
login-workspace = 1
```

Keep any existing `key` in that section. In Cinnamon **Startup Applications**
add a new entry with this command, replacing both paths with real paths:

```text
/usr/bin/python3 "/path/to/zone_workspace_start_live.py" --login --conf "/path/to/zones.conf" --json
```

Set a short delay if Cinnamon offers it. The helper waits for the X11 window
manager, uses a verified logind session, never switches desktops, and starts
only if the selected workspace is active. One attempt per session and config;
it never retries automatically or moves existing windows. The JSON result
distinguishes started, skipped (including duplicate), and failed. The stderr
and stdout of a Startup Applications command are captured by the caller, if
configured; invoking the command manually is an actual launch, not a preview.

To turn it off, remove the startup entry and delete the `login-workspace` key.
That does not remove saved recipes or undo manual placements. No startup entry
is installed automatically.

The isolated X11 checks are not a substitute for a logout/login of a real
Cinnamon desktop. Wayland and a Debian archive submission are separate work.
