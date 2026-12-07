#!/bin/bash
# Verify workspace startup on its own display and bus with test-only desktop entries.
set -eu
cd "$(dirname "$0")/.."
test_root="$(mktemp -d)"
trap 'rm -rf "$test_root"' EXIT
mkdir -m 700 "$test_root"/{home,config,data,cache,run}
env -u DISPLAY -u WAYLAND_DISPLAY -u DBUS_SESSION_BUS_ADDRESS \
    HOME="$test_root/home" XDG_CONFIG_HOME="$test_root/config" \
    XDG_DATA_HOME="$test_root/data" XDG_CACHE_HOME="$test_root/cache" \
    XDG_RUNTIME_DIR="$test_root/run" GDK_BACKEND=x11 GSETTINGS_BACKEND=memory GIO_USE_VFS=local NO_AT_BRIDGE=1 GRIDSNAP_LANG=en \
    PYTHONPATH="$PWD" TEST_ROOT="$test_root" \
    dbus-run-session -- xvfb-run -a -s '-screen 0 1280x900x24' timeout 55 bash -se <<'PRIVATE_X11'
muffin --sm-disable > "$TEST_ROOT/muffin.log" 2>&1 &
wm=$!
trap 'kill "$wm" 2>/dev/null || true; wait "$wm" 2>/dev/null || true' EXIT
for i in $(seq 1 60); do
    xprop -root _NET_SUPPORTING_WM_CHECK | grep -q 'window id' && break
    sleep .1
done
/usr/bin/python3 -B tests/workspace-start-fixture/scenario.py
/usr/bin/python3 -B tests/workspace-start-fixture/editor.py -v
/usr/bin/python3 -B tests/workspace-start-fixture/diagnostics.py -v
/usr/bin/python3 -B tests/workspace-start-fixture/attention.py -v
/usr/bin/python3 -B tests/workspace-start-fixture/remediation.py -v
/usr/bin/python3 -B tests/workspace-start-fixture/target-remediation.py -v
/usr/bin/python3 -B tests/workspace-start-fixture/missing-resource.py -v
PRIVATE_X11
