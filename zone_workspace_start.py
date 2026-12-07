"""Saved workspace recipes and the bounded single-run placement planner."""
import json
import os
import tempfile
import time
from dataclasses import dataclass


RECIPE_VERSION = 1
SIDECAR_SUFFIX = ".workspace-start.json"

# Text fields in a recipe are identifiers and titles, not documents. Keeping the
# bound here also keeps a corrupt sidecar from turning into an unbounded write.
MAX_FIELD = 255

# How often `run` looks for the windows of freshly launched applications.
POLL_INTERVAL = 0.05
# A frozen clock must not turn the bounded poll into an endless loop.
MAX_POLLS = 100000

_DESKTOP_SUFFIX = ".desktop"
_MAPPING_KEYS = ("recipes", "workspaces")


@dataclass(frozen=True)
class Slot:
    """One desktop application in one zone (workspace is a separate argument)."""
    output: str
    zone: str
    app: str        # Desktop application ID, not a path or command.
    wm_class: str   # Exact class, case-insensitive.
    title: str = "" # Optional case-insensitive title substring to disambiguate.


@dataclass(frozen=True)
class Window:
    xid: int
    workspace: int  # EWMH zero-based; sticky or unknown must not match.
    wm_class: str
    title: str = ""


# ---------------------------------------------------------------- recipe files
def sidecar_path(conf_path):
    """The sidecar next to the config: ``<conf stem>.workspace-start.json``."""
    path = os.fspath(conf_path)
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    return os.path.splitext(path)[0] + SIDECAR_SUFFIX


def _text(value, field, *, allow_blank=False):
    if not isinstance(value, str):
        raise ValueError("{0} must be a string, not {1!r}".format(field, value))
    if len(value) > MAX_FIELD:
        raise ValueError(
            "{0} is longer than {1} characters".format(field, MAX_FIELD)
        )
    if not allow_blank and not value.strip():
        raise ValueError("{0} must not be blank".format(field))
    return value


def _desktop_id(value):
    """Validate a desktop application ID: ``name.desktop``, no ``/`` or controls."""
    text = _text(value, "app")
    if not text.endswith(_DESKTOP_SUFFIX) or len(text) <= len(_DESKTOP_SUFFIX):
        raise ValueError(
            "app {0!r} is not a desktop application ID ending in {1}".format(
                text, _DESKTOP_SUFFIX
            )
        )
    if "/" in text:
        raise ValueError("app {0!r} contains '/'".format(text))
    if any(
        ord(char) < 0x20 or 0x7F <= ord(char) <= 0x9F for char in text
    ):
        raise ValueError("app {0!r} contains a control character".format(text))
    return text


def _workspace_number(value):
    if isinstance(value, bool):
        raise ValueError("workspace numbers must be integers, not booleans")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.isdigit():
        number = int(value)
    else:
        raise ValueError(
            "workspace numbers must be non-negative integers, not {0!r}".format(
                value
            )
        )
    if number < 0:
        raise ValueError("workspace numbers must not be negative")
    return number


def _slot_values(raw):
    """The five fields of one raw recipe entry, validated."""
    if not isinstance(raw, dict):
        raise ValueError("a workspace recipe entry must be an object, not {0!r}".format(raw))
    try:
        output = raw["output"]
        zone = raw["zone"]
        app = raw["app"]
        wm_class = raw["wm_class"]
    except KeyError as exc:
        raise ValueError(
            "a workspace recipe entry is missing {0}".format(exc.args[0])
        ) from exc
    title = raw.get("title", "")
    output = _text(output, "output")
    zone = _text(zone, "zone")
    app = _desktop_id(app)
    wm_class = _text(wm_class, "wm_class")
    title = _text(title, "title", allow_blank=True)
    return output, zone, app, wm_class, title


def _slot_from_mapping(raw):
    return Slot(*_slot_values(raw))


def _validate_slot(slot):
    if not isinstance(slot, Slot):
        raise ValueError("a workspace recipe must hold Slot entries, not {0!r}".format(slot))
    _slot_values(
        {
            "output": slot.output,
            "zone": slot.zone,
            "app": slot.app,
            "wm_class": slot.wm_class,
            "title": slot.title,
        }
    )
    return slot


def _validated_recipes(recipes):
    """The whole mapping with validated workspace keys and unique slots."""
    if not isinstance(recipes, dict):
        raise ValueError("workspace recipes must be a mapping, not {0!r}".format(recipes))
    result = {}
    for raw_workspace, raw_slots in recipes.items():
        workspace = _workspace_number(raw_workspace)
        if workspace in result:
            raise ValueError(
                "workspace {0} is listed more than once".format(workspace)
            )
        if isinstance(raw_slots, (str, bytes)) or not isinstance(
            raw_slots, (list, tuple)
        ):
            raise ValueError(
                "workspace {0} must hold a list of recipes".format(workspace)
            )
        slots = []
        seen = set()
        for raw_slot in raw_slots:
            slot = _validate_slot(raw_slot)
            key = (slot.output.casefold(), slot.zone)
            if key in seen:
                raise ValueError(
                    "workspace {0} repeats output {1!r} zone {2!r}".format(
                        workspace, slot.output, slot.zone
                    )
                )
            seen.add(key)
            slots.append(slot)
        result[workspace] = slots
    return result


def _slot_mapping(slot):
    return {
        "output": slot.output,
        "zone": slot.zone,
        "app": slot.app,
        "wm_class": slot.wm_class,
        "title": slot.title,
    }


def load(conf_path):
    """Read a versioned JSON sidecar named <conf stem>.workspace-start.json.
    Return dict[int, list[Slot]]. Missing file is empty. Invalid input raises ValueError.
    """
    path = sidecar_path(conf_path)
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ValueError(
            "failed to read workspace recipes {0}: {1}".format(path, exc)
        ) from exc
    except ValueError as exc:
        raise ValueError(
            "{0} is not valid workspace recipe JSON: {1}".format(path, exc)
        ) from exc

    if not isinstance(raw, dict):
        raise ValueError(
            "{0} must hold a workspace recipe object".format(path)
        )
    version = raw.get("version")
    if isinstance(version, bool) or type(version) is not int or version != RECIPE_VERSION:
        raise ValueError(
            "{0} has unsupported workspace recipe version {1!r}".format(
                path, version
            )
        )

    body = None
    for key in _MAPPING_KEYS:
        if key in raw:
            body = raw[key]
            break
    if body is None:
        raise ValueError(
            "{0} has no workspace recipe mapping".format(path)
        )
    if not isinstance(body, dict):
        raise ValueError(
            "{0} workspace recipe mapping must be an object".format(path)
        )

    result = {}
    for raw_workspace, raw_slots in body.items():
        workspace = _workspace_number(raw_workspace)
        if workspace in result:
            raise ValueError(
                "workspace {0} is listed more than once".format(workspace)
            )
        if not isinstance(raw_slots, list):
            raise ValueError(
                "workspace {0} must hold a list of recipes".format(workspace)
            )
        slots = []
        seen = set()
        for raw_slot in raw_slots:
            slot = _slot_from_mapping(raw_slot)
            key = (slot.output.casefold(), slot.zone)
            if key in seen:
                raise ValueError(
                    "workspace {0} repeats output {1!r} zone {2!r}".format(
                        workspace, slot.output, slot.zone
                    )
                )
            seen.add(key)
            slots.append(slot)
        result[workspace] = slots
    return {workspace: result[workspace] for workspace in sorted(result)}


def save(conf_path, recipes):
    """Validate and atomically save the entire mapping. Never write zones.conf."""
    validated = _validated_recipes(recipes)
    data = {"version": RECIPE_VERSION, "recipes": {}}
    for workspace in sorted(validated):
        data["recipes"][str(workspace)] = [
            _slot_mapping(slot) for slot in validated[workspace]
        ]
    text = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"

    path = sidecar_path(conf_path)
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    fd, temporary = tempfile.mkstemp(
        prefix=".workspace-start-", suffix=".tmp", dir=directory or "."
    )
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise

    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    try:
        dir_fd = os.open(directory or ".", os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


# -------------------------------------------------------------------- matching
def _window_records(windows):
    """A de-duplicated list of windows, or None when the backend failed."""
    try:
        source = windows() if callable(windows) else windows
    except Exception:
        return None
    if source is None:
        return None
    try:
        items = list(source)
    except Exception:
        return None
    result = []
    seen = set()
    for window in items:
        try:
            xid = window.xid
            hash(xid)
        except Exception:
            continue
        if xid in seen:
            continue
        seen.add(xid)
        result.append(window)
    return result


def _on_workspace(window, workspace):
    """Strict EWMH equality: sticky/unknown (or a non-integer) never matches."""
    value = getattr(window, "workspace", None)
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value >= 0
        and value == workspace
    )


def _matches(window, slot):
    wm_class = getattr(window, "wm_class", "")
    slot_class = getattr(slot, "wm_class", "")
    if not isinstance(wm_class, str) or not isinstance(slot_class, str):
        return False
    if not slot_class.strip():
        return False
    if wm_class.casefold() != slot_class.casefold():
        return False
    title_filter = getattr(slot, "title", "") or ""
    if title_filter:
        if not isinstance(title_filter, str):
            return False
        title = getattr(window, "title", "")
        if not isinstance(title, str):
            return False
        if title_filter.casefold() not in title.casefold():
            return False
    return True


def _target(targets, slot):
    if not isinstance(targets, dict):
        return None
    try:
        return targets.get((slot.output, slot.zone))
    except (KeyError, TypeError):
        return None


def _shared_indices(candidate_sets):
    owners = {}
    for index, windows in candidate_sets.items():
        for window in windows:
            owners.setdefault(window.xid, set()).add(index)
    shared = set()
    for indices in owners.values():
        if len(indices) > 1:
            shared |= indices
    return shared


def _plan(workspace, slots, targets, windows, available):
    """Statuses before side effects, the matching windows and the launch list.

    A status is one of no-target, no-app, ambiguous, existing, or None for a
    slot that has to launch its application.  ``preview`` turns None into
    ready; ``run`` launches those slots.
    """
    count = len(slots)
    statuses = [None] * count
    candidates = [[] for _ in range(count)]

    for index, slot in enumerate(slots):
        if _target(targets, slot) is None:
            statuses[index] = "no-target"
            continue
        candidates[index] = [
            window
            for window in windows
            if _on_workspace(window, workspace) and _matches(window, slot)
        ]

    shared = _shared_indices(
        {
            index: candidates[index]
            for index in range(count)
            if statuses[index] is None
        }
    )
    for index in range(count):
        if statuses[index] is not None:
            continue
        if index in shared or len(candidates[index]) > 1:
            statuses[index] = "ambiguous"
        elif len(candidates[index]) == 1:
            statuses[index] = "existing"

    pending = [index for index in range(count) if statuses[index] is None]

    # An application already open in any local slot must not be launched again.
    local_apps = set()
    for index, windows_for_slot in enumerate(candidates):
        if not windows_for_slot:
            continue
        app = getattr(slots[index], "app", None)
        if isinstance(app, str):
            local_apps.add(app)

    availability = {}
    for index in pending:
        app = getattr(slots[index], "app", "")
        if app not in availability:
            try:
                availability[app] = bool(available(app))
            except Exception:
                availability[app] = False
        if not availability[app]:
            statuses[index] = "no-app"

    waiting = [index for index in pending if statuses[index] is None]
    per_app = {}
    for index in waiting:
        per_app.setdefault(getattr(slots[index], "app", ""), []).append(index)
    for app, indices in per_app.items():
        if len(indices) > 1 or app in local_apps:
            for index in indices:
                statuses[index] = "ambiguous"

    return statuses, candidates, [
        index for index in range(count) if statuses[index] is None
    ]


def preview(workspace, slots, targets, windows, available):
    """Return list of status codes in slot order without side effects.
    targets maps (output, zone) to px rect; available(desktop_id) returns bool.
    Codes: ready, existing, no-target, no-app, ambiguous.
    """
    slots = list(slots)
    if not slots:
        return []
    records = _window_records(windows)
    if records is None:
        return ["ambiguous"] * len(slots)
    statuses, _candidates, _pending = _plan(
        workspace, slots, targets, records, available
    )
    return ["ready" if status is None else status for status in statuses]


# ------------------------------------------------------------------------- run
def _current_is(current, workspace):
    try:
        value = current()
    except Exception:
        return False
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value == workspace
    )


def _place(place, window, slot, rect):
    try:
        return bool(place(window, slot, rect))
    except Exception:
        return False


def _launch(launch, app):
    try:
        return bool(launch(app))
    except Exception:
        return False


def _clock_value(clock):
    try:
        return float(clock())
    except Exception:
        return None


def _fill(statuses, indices, code):
    for index in indices:
        if statuses[index] is None:
            statuses[index] = code


def run(workspace, slots, targets, *, windows, available, launch, place,
        current, restore=False, timeout=8.0, clock=None, sleep=None):
    """Return one result code per slot, in input order. Callbacks:
    windows()->list[Window] (raise on backend failure); current()->workspace|None;
    available(app)->bool; launch(app)->bool; place(window, slot, rect)->bool.
    Inject clock/sleep (default monotonic/sleep). Never place if current != workspace,
    never use preexisting XIDs on other workspaces, never claim a window twice.
    Launch independent jobs before waiting. Refuse same-window ambiguity.
    Codes: placed, existing, no-target, no-app, ambiguous, launch-failed, timeout,
    place-failed, workspace-changed. Only restore explicitly moves existing windows.
    """
    slots = list(slots)
    if not slots:
        return []
    clock = clock or time.monotonic
    sleep = sleep or time.sleep
    count = len(slots)

    # Start and Restore are only allowed on the active workspace.
    if not _current_is(current, workspace):
        return ["workspace-changed"] * count

    # The prelaunch snapshot is global: every XID in it is off limits forever,
    # including one that later moves onto the current workspace.
    records = _window_records(windows)
    if records is None:
        return ["ambiguous"] * count
    prelaunch = {window.xid for window in records}

    statuses, candidates, pending = _plan(
        workspace, slots, targets, records, available
    )

    # Restore is the only mode that moves windows that were already open.
    if restore:
        changed = False
        for index in range(count):
            if statuses[index] != "existing":
                continue
            if changed or not _current_is(current, workspace):
                changed = True
                statuses[index] = "workspace-changed"
                continue
            window = candidates[index][0]
            rect = _target(targets, slots[index])
            if _place(place, window, slots[index], rect):
                statuses[index] = "placed"
            else:
                statuses[index] = "place-failed"
        if changed:
            _fill(statuses, range(count), "workspace-changed")
            return statuses

    # Launch every independent job first, then wait for the whole batch.
    launched = []
    for index in pending:
        if not _current_is(current, workspace):
            statuses[index] = "workspace-changed"
            continue
        if _launch(launch, getattr(slots[index], "app", "")):
            launched.append(index)
        else:
            statuses[index] = "launch-failed"

    if launched:
        now = _clock_value(clock)
        if now is None:
            _fill(statuses, launched, "ambiguous")
            launched = []
        else:
            try:
                limit = max(0.0, float(timeout))
            except (TypeError, ValueError):
                limit = 0.0
            deadline = now + limit

            claimed = set()
            waiting = list(launched)
            try:
                max_polls = max(
                    1, min(MAX_POLLS, int(limit / POLL_INTERVAL) + 2)
                )
            except (OverflowError, ValueError):
                max_polls = MAX_POLLS
            polls = 0
            first_pass = True
            while waiting:
                now = _clock_value(clock)
                if now is None:
                    _fill(statuses, waiting, "ambiguous")
                    break
                if not first_pass and now >= deadline:
                    _fill(statuses, waiting, "timeout")
                    break
                if polls >= max_polls:
                    _fill(statuses, waiting, "timeout")
                    break
                first_pass = False
                polls += 1
                if not _current_is(current, workspace):
                    _fill(statuses, waiting, "workspace-changed")
                    break

                snapshot = _window_records(windows)
                if snapshot is None:
                    _fill(statuses, waiting, "ambiguous")
                    break
                fresh = [
                    window
                    for window in snapshot
                    if window.xid not in prelaunch
                    and window.xid not in claimed
                    and _on_workspace(window, workspace)
                ]
                candidate_sets = {
                    index: [
                        window
                        for window in fresh
                        if _matches(window, slots[index])
                    ]
                    for index in waiting
                }
                shared = _shared_indices(candidate_sets)

                # Multiple compatible new windows for one slot, or one new
                # window matching several slots: do not guess.
                ambiguous_now = [
                    index
                    for index in waiting
                    if index in shared or len(candidate_sets[index]) > 1
                ]
                for index in ambiguous_now:
                    statuses[index] = "ambiguous"
                waiting = [
                    index for index in waiting if index not in ambiguous_now
                ]

                for index in list(waiting):
                    matched = [
                        window
                        for window in candidate_sets[index]
                        if window.xid not in claimed
                    ]
                    if len(matched) != 1 or index in shared:
                        continue
                    if not _current_is(current, workspace):
                        _fill(statuses, waiting, "workspace-changed")
                        waiting = []
                        break
                    window = matched[0]
                    rect = _target(targets, slots[index])
                    claimed.add(window.xid)
                    if _place(place, window, slots[index], rect):
                        statuses[index] = "placed"
                    else:
                        statuses[index] = "place-failed"
                    waiting.remove(index)

                if not waiting:
                    break
                now = _clock_value(clock)
                if now is None:
                    _fill(statuses, waiting, "ambiguous")
                    break
                remaining = deadline - now
                if remaining <= 0:
                    _fill(statuses, waiting, "timeout")
                    break
                try:
                    sleep(min(POLL_INTERVAL, remaining))
                except Exception:
                    _fill(statuses, waiting, "timeout")
                    break

    _fill(statuses, range(count), "ambiguous")
    return statuses


RETRYABLE = frozenset({"timeout", "place-failed", "no-target", "retry-no-window"})


def result_counts(statuses):
    """Return (placed, kept, needs_attention); unknown codes need attention."""
    placed = 0
    kept = 0
    total = 0
    for status in statuses:
        total += 1
        if status == "placed":
            placed += 1
        elif status == "existing":
            kept += 1
    return placed, kept, total - placed - kept


def retry_existing(workspace, slot, slots, targets, *, windows, place, current):
    """Try one saved slot, with freshly observed local windows, never launching.

    Callbacks same as run(). Return placed, no-target, ambiguous, retry-no-window,
    workspace-changed, recipe-changed or place-failed. Fail closed if slot not in
    current complete recipe. Never take a candidate that also matches another
    assigned slot, even if that other slot has no available target. No effects
    other than a single place() for a unique eligible local window.
    """
    slots = list(slots)

    # The request must still name an assignment from the complete saved recipe.
    index = None
    for candidate_index, candidate in enumerate(slots):
        if candidate == slot:
            index = candidate_index
            break
    if index is None:
        return "recipe-changed"

    if not _current_is(current, workspace):
        return "workspace-changed"

    rect = _target(targets, slot)
    if rect is None:
        return "no-target"

    records = _window_records(windows)
    if records is None:
        return "ambiguous"

    local = [window for window in records if _on_workspace(window, workspace)]
    candidate_sets = {
        candidate_index: [
            window for window in local if _matches(window, candidate)
        ]
        for candidate_index, candidate in enumerate(slots)
    }

    # A window matching any other assigned slot is off limits, whether or not
    # that slot has a usable target or its own window.
    shared = _shared_indices(candidate_sets)
    candidates = candidate_sets[index]
    if index in shared or len(candidates) > 1:
        return "ambiguous"
    if not candidates:
        return "retry-no-window"

    if not _current_is(current, workspace):
        return "workspace-changed"
    if not _place(place, candidates[0], slot, rect):
        return "place-failed"
    return "placed"
