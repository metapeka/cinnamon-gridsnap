# Workspace diagnostics and retry of one existing window

The shipped baseline has basic result text already. Replace only the last-run
presentation with a compact number summary plus one reason per failed zone.
Add explicit **retry placement** for a failed zone only; it must never launch an
app again. If a timed-out app is still absent, show that there is no matching
window yet. Re-read the saved recipe, active workspace and available output for
every attempt. No request to apply or modify the running installation.

- [x] ReportCore: implement the agreed result_counts and retry_existing functions
  at the end of zone_workspace_start.py, reusing existing _window_records,
  _matches, _on_workspace, _current_is, _target and _place. Do not change existing
  matching/run/save/preview functions or use X11 here.
- [x] ReportUI: edit only zone_workspace_start_ui.py. Leave existing Start,
  Restore, assignment editing, handler names and layout alone except replacing
  _start_done's raw result text with a compact last-run result beside the existing
  messages. Use workspace_start.result_counts(values) and the existing _status_text.
  Provide a local GTK warning/result per affected slot and a button named
  workspace-start-retry only for RETRYABLE statuses. Its reporting scope is exactly
  that page and Slot. Preserve successful results when a retry returns. Do not
  use the full start() again. New backend API is retry(workspace, slot, on_done);
  callback is on_done(result_code: str, error: str | None) on GTK thread.
  Gate callback/button on same active workspace, same successful saved snapshot
  (list equality against the last-run slots), no dirty/pending state, and no
  running action. After calling retry, disable retry buttons until callback, guard
  destroyed dialog and generation, and recheck state immediately before sending.
  Updated status strings come from _status_text. Keep the scope to these methods
  and widgets, aim for under 110 changed lines. No other module.
- [x] Coordinator: own live backend wiring and translations. Run frozen method,
  GTK and real private Muffin/Xvfb smoke. Reapply the patch set to a clean clone.
  Do not deploy, touch global hotkeys or start any actual configured app.

The first mode E check found a hidden GTK retry button. A separate integration pass repaired the display and rechecked the same frozen suite without restarting the workers.
