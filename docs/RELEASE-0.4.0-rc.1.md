# GridSnap 0.4.0-rc.1 — release notes

**Status:** local release candidate for Cinnamon on X11. Tag `v0.4.0-rc.1` is not created; nothing is published.

## Included

- **On screen** — edit the selected monitor's draft on the desktop; the live canvas never saves or switches workspace.
- **Immediate app labels** — saved assignments show in each zone without Preview; narrow zones ellipsize.
- **Persistent themes** — the chosen preset lives in `theme-selection.conf` and survives restart; `theme.conf` still supplies the palette.
- **Workspace startup** — edit and save any Cinnamon workspace's recipe without switching; Start/Restore stay limited to the active workspace.
- **Pending assignments** — an app without a declared window class (MAX is the real case) can be saved. The slot remains after Save, is shown on the canvas, and is skipped by Start/Restore/matching/retry until a class is provided.
- **Remember this desk** — adds assignments from active-workspace windows; existing assignments are kept.
- **Application chooser** — localized names, desktop IDs, icons, prefix-ranked search, not-installed labels.
- **Desktop grid** — optional passive per-desktop overlay; a compositor is required.

## Versions

- Git tag `v0.4.0-rc.1`: not created.
- Debian `0.4.0~rc.1-1`: `~` sorts before final `0.4.0`; `0.4.0-rc.1` would parse as another upstream version.
- AUR stays `0.3.0`; no rc.1 AUR package.

## Scope and verification

X11 target; Wayland and per-workspace zone sets are excluded.

Local: full suite `1720` run, `1657` pass, `63` skip; man-page i18n `14` pass; package checks and update from published `0.3.0` in a temporary profile passed. No GitHub CI for this commit, no publication, no system-wide install claim. The coordinator independently finishes version identity/gate, builds and inspection, clean install/rollback, Cinnamon/X11 acceptance, artifact audit, tag, and publication.

Gate: [RELEASE-CHECKLIST-0.4.0-rc.1.md](RELEASE-CHECKLIST-0.4.0-rc.1.md).

References: `Makefile` (`check-version`), `debian/changelog`, `PKGBUILD`, `zone_workspace_start.py`, `zone_workspace_start_ui.py`, `zone_workspace_start_live.py`, `zone_theme.py`, `zone-picker.py`.
