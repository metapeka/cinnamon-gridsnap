"""Saved workspace recipes and the bounded single-run placement planner."""
import ipaddress
import json
import os
import re
import stat
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from zone_i18n import _


RECIPE_VERSION = 1
SIDECAR_SUFFIX = ".workspace-start.json"

# Text fields in a recipe are identifiers and titles, not documents. Keeping the
# bound here also keeps a corrupt sidecar from turning into an unbounded write.
MAX_FIELD = 255
MAX_RESOURCE = 4096

# How often `run` looks for the windows of freshly launched applications.
POLL_INTERVAL = 0.05
# A frozen clock must not turn the bounded poll into an endless loop.
MAX_POLLS = 100000

_DESKTOP_SUFFIX = ".desktop"
_MAPPING_KEYS = ("recipes", "workspaces")
_BAD_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")
_ESCAPE = re.compile(r"%[0-9a-fA-F]{2}")
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


@dataclass(frozen=True)
class Slot:
    """One desktop application in one zone (workspace is a separate argument)."""
    output: str
    zone: str
    app: str        # Desktop application ID, not a path or command.
    wm_class: str   # Exact class, case-insensitive; blank means the class is pending.
    title: str = "" # Optional case-insensitive title substring to disambiguate.
    resource: str = ""  # Optional absolute path or URL, as entered.


def needs_class(slot):
    """Whether this assignment still needs a window class before it can match.

    An empty (or whitespace-only) class is a saved but incomplete assignment: it
    can be edited and saved, but must never be launched, matched, moved or retried.
    """
    wm_class = getattr(slot, "wm_class", "")
    return not (isinstance(wm_class, str) and wm_class.strip())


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


def _has_controls(text):
    return any(ord(char) < 0x20 or 0x7F <= ord(char) <= 0x9F for char in text)


def _local_uri(path, check_local):
    if not path.startswith("/") or path.startswith("//"):
        raise ValueError(_("Use an absolute local path."))
    local = Path(path)
    uri = local.as_uri()
    if not check_local:
        return uri
    # Check what Gio will receive, not a spelling with redundant path components.
    path = str(local)
    try:
        mode = os.stat(path).st_mode
    except FileNotFoundError:
        mode = None  # A saved path may be temporarily unavailable.
    except OSError as exc:
        raise ValueError(_("The local resource cannot be checked.")) from exc
    if mode is None or not stat.S_ISDIR(mode):
        if (local.suffix.casefold() == _DESKTOP_SUFFIX
                or (mode is not None and (
                    not stat.S_ISREG(mode) or mode & 0o111
                    or Path(os.path.realpath(path)).suffix.casefold() == _DESKTOP_SUFFIX))):
            raise ValueError(_("Use a directory or a non-executable file."))
    return uri


def local_resource_missing(uri):
    """Whether a validated local file URI names a path that is not present.

    HTTP(S) resources are never probed. A dangling symlink counts as missing;
    a path that exists but cannot be inspected stays usable.
    """
    if not isinstance(uri, str) or not uri.startswith("file:"):
        return False
    try:
        path = unquote(urlsplit(uri).path, errors="strict")
    except (UnicodeError, ValueError):
        return False
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        return False
    return False


def resource_uri(value, *, check_local=True):
    """Validate an optional resource and return its single URI, without expansion."""
    if not isinstance(value, str) or len(value) > MAX_RESOURCE:
        raise ValueError(_("The resource must be text no longer than {} characters.").format(MAX_RESOURCE))
    if not value:
        return ""
    if _has_controls(value) or any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ValueError(_("The resource contains invalid characters."))
    if value.startswith("/"):
        return _local_uri(value, check_local)

    try:
        if value[0].isspace() or _BAD_ESCAPE.search(value) or _has_controls(unquote(value)):
            raise ValueError
        url = urlsplit(value)
        if url.scheme == "file":
            if url.netloc.lower() not in ("", "localhost") or "?" in value or "#" in value:
                raise ValueError
            path = unquote(url.path, errors="strict")
        elif url.scheme in ("http", "https"):
            if any(char.isspace() for char in value) or "\\" in value:
                raise ValueError
            if not url.hostname or url.username is not None or "%" in url.netloc:
                raise ValueError
            if url.netloc.startswith("["):
                host = "[{}]".format(ipaddress.IPv6Address(url.hostname))
                tail = url.netloc.partition("]")[2]
                if tail and not tail.startswith(":"):
                    raise ValueError
            else:
                host = url.hostname.encode("idna").decode("ascii").lower()
                if not all(_HOST_LABEL.fullmatch(label) for label in host.removesuffix(".").split(".")):
                    raise ValueError
            port = url.port
            if url.netloc.endswith(":"):
                raise ValueError
            if port is not None and port != (443 if url.scheme == "https" else 80):
                host += f":{port}"
            # Preserve escapes (including encoded delimiters) and empty query/fragment markers.
            suffix = url.path or "/"
            if "?" in value.partition("#")[0]:
                suffix += "?" + url.query
            if "#" in value:
                suffix += "#" + url.fragment
            suffix = quote(suffix, safe="/?:@!$&'()*+,;=%#")
            return f"{url.scheme}://{host}" + _ESCAPE.sub(lambda match: match[0].upper(), suffix)
        else:
            raise ValueError
    except ValueError:
        raise ValueError(_("Use an absolute local path, local file URI, or HTTP(S) URL without credentials.")) from None
    return _local_uri(path, check_local)


def _slot_values(raw, *, check_local=False):
    """The fields of one raw recipe entry, validated."""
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
    # A blank class is a valid pending assignment, not a malformed one.
    wm_class = _text(wm_class, "wm_class", allow_blank=True)
    title = _text(title, "title", allow_blank=True)
    resource = raw.get("resource", "")
    resource_uri(resource, check_local=check_local)
    return output, zone, app, wm_class, title, resource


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
            "resource": slot.resource,
        }, check_local=True,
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
    data = {
        "output": slot.output,
        "zone": slot.zone,
        "app": slot.app,
        "wm_class": slot.wm_class,
        "title": slot.title,
    }
    if slot.resource:
        data["resource"] = slot.resource
    return data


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


def _matches(window, slot, *, check_title=True):
    wm_class = getattr(window, "wm_class", "")
    slot_class = getattr(slot, "wm_class", "")
    if not isinstance(wm_class, str) or not isinstance(slot_class, str):
        return False
    if not slot_class.strip():
        return False
    if wm_class.casefold() != slot_class.casefold():
        return False
    title_filter = (getattr(slot, "title", "") or "") if check_title else ""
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


def target_diagnosis(slot, outputs):
    """Explain a missing placement target in an observed layout snapshot.

    ``outputs`` is the monitor -> {zone: rect} mapping returned by
    Backend.outputs; the dialog page passes its current ``outputs`` state.
    Return {"state", "output", "zone"} without mutating or expanding anything.
    state is "missing-monitor" when a non-empty snapshot has no monitor naming
    slot.output (case-insensitive), "missing-zone" when that monitor exists but
    lacks slot.zone exactly, "present" when both are found, and "unavailable"
    when the snapshot is not a non-empty mapping, has no string monitor name, or
    the slot names are not strings. A present result only means the same
    equality Backend._targets uses holds; it is not a usable-rect guarantee.
    """
    output = getattr(slot, "output", None)
    zone = getattr(slot, "zone", None)
    result = {"state": "unavailable", "output": output, "zone": zone}
    if not isinstance(outputs, Mapping) or not outputs:
        return result
    if not isinstance(output, str) or not isinstance(zone, str):
        return result
    wanted = output.casefold()
    matched = None
    named = False
    for name in outputs:
        if isinstance(name, str):
            named = True
            if name.casefold() == wanted:
                matched = name
    if matched is None:
        result["state"] = "missing-monitor" if named else "unavailable"
        return result
    zones = outputs[matched]
    result["state"] = (
        "present" if isinstance(zones, Mapping) and zone in zones else "missing-zone"
    )
    return result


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


def _resource_groups(slots):
    """Group same-app assignments where class alone cannot identify a resource.

    Pending assignments are not part of any group: they cannot own or claim a
    window until a class is applied.
    """
    per_app = {}
    for index, slot in enumerate(slots):
        if needs_class(slot):
            continue
        per_app.setdefault(getattr(slot, "app", ""), []).append(index)
    return {app: indices for app, indices in per_app.items()
            if len(indices) > 1 and any(getattr(slots[i], "resource", "") for i in indices)}


def _has_title(slot):
    title = getattr(slot, "title", "")
    return isinstance(title, str) and bool(title.strip())


def _plan(workspace, slots, targets, windows, available, supports_resource, groups):
    """Return initial statuses, local window candidates, and pending launch URIs."""
    count = len(slots)
    statuses = [None] * count
    uris = [""] * count
    candidates = {}
    local = [window for window in windows if _on_workspace(window, workspace)]
    resource_indices = {index for indices in groups.values() for index in indices}

    for index, slot in enumerate(slots):
        if needs_class(slot):
            statuses[index] = "pending-class"
            continue
        if _target(targets, slot) is None:
            statuses[index] = "no-target"
        if statuses[index] is None or index in resource_indices:
            candidates[index] = [window for window in local if _matches(window, slot)]
        if statuses[index] is None or index in resource_indices:
            try:
                uris[index] = resource_uri(getattr(slot, "resource", ""))
            except ValueError:
                if statuses[index] is None:
                    statuses[index] = "invalid-resource"
                uris[index] = None
            else:
                if statuses[index] is None and local_resource_missing(uris[index]):
                    statuses[index] = "missing-resource"

    shared = _shared_indices(candidates)
    for index, windows_for_slot in candidates.items():
        if statuses[index] is not None:
            continue
        if (index in shared or len(windows_for_slot) > 1
                or (index in resource_indices and not _has_title(slots[index]))):
            statuses[index] = "ambiguous"
        elif windows_for_slot:
            statuses[index] = "existing"

    # App-only recipes keep the original one-launch-per-app policy. Distinct
    # resources may launch independently only when title filters can identify
    # their windows and there is no unowned local window of that application's class.
    local_apps = {getattr(slots[i], "app", "") for i, matches in candidates.items() if matches}
    availability = {}
    waiting = {}
    for index, slot in enumerate(slots):
        if statuses[index] is not None:
            continue
        app = getattr(slot, "app", "")
        if app not in availability:
            try:
                availability[app] = bool(available(app))
            except Exception:
                availability[app] = False
        if not availability[app]:
            statuses[index] = "no-app"
            continue
        if uris[index] and supports_resource is not None:
            try:
                supported = bool(supports_resource(app, uris[index]))
            except Exception:
                supported = False
            if not supported:
                statuses[index] = "unsupported-resource"
                continue
        waiting.setdefault(app, []).append(index)

    for app, pending in waiting.items():
        group = groups.get(app)
        if group is None:
            if len(pending) > 1 or app in local_apps:
                _fill(statuses, pending, "ambiguous")
            continue
        if any(not _has_title(slots[i]) for i in group):
            _fill(statuses, pending, "ambiguous")
            continue
        owned = {window.xid for i in group if i not in shared and len(candidates[i]) == 1
                 for window in candidates[i]}
        if any(window.xid not in owned and any(
                _matches(window, slots[i], check_title=False) for i in group) for window in local):
            _fill(statuses, pending, "ambiguous")
            continue
        for index in pending:
            if sum(uris[i] == uris[index] for i in group) > 1:
                statuses[index] = "ambiguous"

    return statuses, candidates, {i: uris[i] for i in range(count) if statuses[i] is None}


def preview(workspace, slots, targets, windows, available, *, supports_resource=None):
    """Return list of status codes in slot order without side effects.
    targets maps (output, zone) to px rect; available(desktop_id) returns bool.
    Optional supports_resource(desktop_id, uri) checks the selected app's capability.
    Codes: ready, existing, no-target, no-app, ambiguous, invalid-resource,
    unsupported-resource, missing-resource, pending-class.
    """
    slots = list(slots)
    if not slots:
        return []
    records = _window_records(windows)
    if records is None:
        return ["ambiguous"] * len(slots)
    statuses, _candidates, _pending = _plan(
        workspace, slots, targets, records, available, supports_resource, _resource_groups(slots)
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


def _launch(launch, app, uri):
    try:
        return bool(launch(app, uri) if uri else launch(app))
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
        current, restore=False, timeout=8.0, clock=None, sleep=None, supports_resource=None):
    """Return one result code per slot, in input order. Callbacks:
    windows()->list[Window] (raise on backend failure); current()->workspace|None;
    available(app)->bool; launch(app[, uri])->bool; place(window, slot, rect)->bool.
    Optional supports_resource(app, uri)->bool is checked before resource launches.
    Inject clock/sleep (default monotonic/sleep). Never place if current != workspace,
    never use preexisting XIDs on other workspaces, never claim a window twice.
    Launch independent jobs before waiting. Refuse same-window ambiguity.
    Codes: placed, existing, no-target, no-app, ambiguous, launch-failed, timeout,
    invalid-resource, unsupported-resource, missing-resource, place-failed,
    workspace-changed, pending-class.
    Only restore explicitly moves existing windows. A pending-class slot is never
    launched, matched, moved or retried; other slots are processed normally.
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

    groups = _resource_groups(slots)
    statuses, candidates, pending = _plan(
        workspace, slots, targets, records, available, supports_resource, groups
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
    for index, uri in pending.items():
        if not _current_is(current, workspace):
            statuses[index] = "workspace-changed"
            continue
        if _launch(launch, getattr(slots[index], "app", ""), uri):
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

            # A new window must match only one assignment, not merely one of
            # the slots still waiting on this poll.
            resource_peers = {i for group in groups.values() if any(i in launched for i in group)
                              for i in group}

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
                    for index in resource_peers.union(waiting)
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

    # An incomplete assignment must not match or move anything until its class
    # is applied; retrying it would otherwise guess from an empty filter.
    if needs_class(slot):
        return "pending-class"

    if not _current_is(current, workspace):
        return "workspace-changed"

    rect = _target(targets, slot)
    if rect is None:
        return "no-target"

    if getattr(slot, "app", "") in _resource_groups(slots) and not _has_title(slot):
        return "ambiguous"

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


_ATTENTION_LABELS = ("layout", "app", "window", "workspace", "other")

_ATTENTION_CAUSES = {
    "no-target": 0,
    "no-app": 1,
    "pending-class": 1,
    "invalid-resource": 1,
    "unsupported-resource": 1,
    "missing-resource": 1,
    "launch-failed": 1,
    "ambiguous": 2,
    "timeout": 2,
    "place-failed": 2,
    "retry-no-window": 2,
    "workspace-changed": 3,
    "recipe-changed": 3,
}


def attention_groups(statuses):
    """Return nonzero (cause, count) pairs in layout, app, window, workspace,
    other order.

    Ignore placed/existing. Categorize no-target as layout; no-app,
    pending-class, invalid-resource, unsupported-resource, missing-resource and
    launch-failed as app; ambiguous,
    timeout, place-failed and retry-no-window as window; workspace-changed and
    recipe-changed as workspace. All remaining statuses, missing or non-string
    values count as other. Accept any iterable and do not mutate inputs. Empty
    input returns ().
    """
    counts = [0, 0, 0, 0, 0]
    for status in statuses:
        if not isinstance(status, str):
            counts[4] += 1
        elif status in ("placed", "existing"):
            continue
        else:
            counts[_ATTENTION_CAUSES.get(status, 4)] += 1
    return tuple(
        (label, count) for label, count in zip(_ATTENTION_LABELS, counts) if count
    )


def remediation_key(status):
    """Return a stable hint key for selected report statuses, or None.

    no-target -> layout; pending-class -> class;
    invalid-resource/unsupported-resource/missing-resource -> resource;
    ambiguous -> match; workspace-changed -> workspace;
    retry-no-window -> open.
    Empty, unknown, non-string and all other statuses yield None.
    """
    if not isinstance(status, str):
        return None
    if status == "no-target":
        return "layout"
    if status == "pending-class":
        return "class"
    if status in ("invalid-resource", "unsupported-resource", "missing-resource"):
        return "resource"
    if status == "ambiguous":
        return "match"
    if status == "workspace-changed":
        return "workspace"
    if status == "retry-no-window":
        return "open"
    return None
