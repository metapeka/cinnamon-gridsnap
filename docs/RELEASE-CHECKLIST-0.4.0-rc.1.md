# Release checklist — GridSnap 0.4.0-rc.1

**Status:** local candidate; not tagged, published, or system-installed. Local test and package results are recorded below. The release coordinator independently finishes the remaining gates. Release notes: [RELEASE-0.4.0-rc.1.md](RELEASE-0.4.0-rc.1.md).

`[x]` recorded · `[ ]` pending

## 1. Identity and freeze

- [ ] Freeze the commit and record its hash: `________________`
- [x] Scope: Cinnamon/X11; Wayland and per-workspace zone sets excluded.
- [x] Release date: 2026-12-08.
- [ ] Apply and verify the release identity:
  - canonical source `VERSION` = `0.4.0-rc.1`
  - `man/gridsnap.1` `.TH` = `gridsnap 0.4.0-rc.1`
  - top `debian/changelog` = `0.4.0~rc.1-1`
  - Git tag = `v0.4.0-rc.1` (not created)
  - AUR `PKGBUILD` = `pkgver=0.3.0`, `pkgrel=1`, unchanged
- [ ] `make check-version` passes with the prerelease mapping: Debian `~` spelling, AUR pin older than canonical, man and source equal.

## 2. Local verification recorded

| Gate | Result |
|---|---|
| Full local suite | `1720` run, `1657` pass, `63` skip — passed |
| Man-page i18n | `14` pass — passed |
| Package checks | passed |
| Update from published `0.3.0` in a temporary profile | passed |
| GitHub CI for this commit | not run — no claim |

No publication, tag, or system-wide install claim follows from these results.

## 3. Build and package gates

- [ ] `make tarball` → `dist/gridsnap-0.4.0-rc.1.tar.gz`; inspect contents.
- [ ] `make deb` → `dist/gridsnap_0.4.0~rc.1-1_all.deb`; `DEBIAN/control` carries exactly `0.4.0~rc.1-1`.
- [ ] Stock `dpkg-buildpackage -b -us -uc`; `dpkg-deb -I`/`-c`; `lintian` has no release-blocking output.
- [ ] Debian ordering: `0.4.0~rc.1-1` > `0.3.0-1`, < `0.4.0-1`, < `0.4.0~rc.2-1`; record raw output.
- [ ] Tarball clean install/uninstall in a disposable prefix; `--version` reports `0.4.0-rc.1`; installed man pages present.
- [ ] DEB clean install, rollback, and purge in a disposable environment; user configuration survives purge.
- [ ] AUR not built: `make aur` refuses the prerelease; no rc.1 checksum or `.SRCINFO`.

## 4. Cinnamon/X11 acceptance

- [ ] **On screen** opens and closes the live draft without saving or switching workspace.
- [ ] Saved app labels appear immediately on the canvas without Preview and stay scoped to the selected workspace/monitor.
- [ ] Theme selection survives restart; deleting the selection falls back to `theme.conf` or the default palette.
- [ ] Workspace startup: edit and save a non-active tab without switching; Start/Restore are refused there.
- [ ] Pending class: assign a MAX-like app without a class, Save, reopen; the slot remains, is shown on the canvas, and Start/Restore skip it until a class is applied.
- [ ] **Remember this desk** adds only empty assignments; existing assignments are kept.
- [ ] Application chooser: localized name and desktop ID search, icons, and the not-installed label.
- [ ] Desktop grid: per-desktop toggle, compositor requirement, and saved layout after re-toggle.

## 5. Artifact audit

- [ ] No personal configuration, templates, workspace-start sidecars, theme files, generated GTK theme, history/placement state, shortcuts/autostart entries, or applet copies.
- [ ] No build output: `dist/`, `build/`, `locale/`, `man/build/`, debhelper directories, `__pycache__/`, `*.pyc`, `*.deb`, `*.tar.gz`.
- [ ] Shipped `zones.conf` is the generic tracked layout, not a personal layout.
- [ ] `PKGBUILD` still names the `v0.3.0` source and checksum; no rc.1 hash is invented.

## 6. Publication and sign-off

Publication is out of scope for this preparation:

- [ ] Coordinator approval before tag, push, GitHub Release, Debian upload, or AUR work.
- [ ] After the tag exists: verify the tag archive and compute the hash for the future AUR update. rc.1 AUR publication is not part of this candidate.

| Role | Name | Date | Result |
|---|---|---|---|
| Release coordinator | | | |
| Packaging | | | |
| Cinnamon/X11 acceptance | | | |

Ready only when every gate above has recorded raw output. No CI run, publication, or system-wide install claim may be substituted.
