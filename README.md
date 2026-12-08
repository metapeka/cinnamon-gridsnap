# GridSnap for Cinnamon

[**English**](README.md) · [简体中文](README.zh.md) · [Русский](README.ru.md)

Draw zones for each workspace, assign apps, and move windows into place with a key.

**Requires Cinnamon on X11. Wayland is not supported.**

[**Install**](#install) · [**Quick start**](#quick-start) · [**Hotkeys**](#hotkeys) · [**Documentation**](#documentation)

<!-- section: install -->
<a name="install"></a>

## Install

Open [Releases](https://github.com/metapeka/cinnamon-gridsnap/releases) for published versions. To try this checkout, run the launcher installer from the project folder:

```bash
./install-launcher.sh
```

On Debian, the editor needs Python 3, PyGObject (GTK 3), libX11 and xprop. Then open **GridSnap** from the Cinnamon menu.

<details>
<summary>Build a local package (optional; needs make, dpkg-deb, gettext, po4a)</summary>

```bash
make deb
make tarball
```

The AUR recipe stays at 0.3.0.
</details>

<!-- section: quick-start -->
<a name="quick-start"></a>

## Quick start

1. **Draw zones.** Double-click the canvas to add a zone, drag to move or resize it, then **Save**. The workspace selector changes what you edit without switching Cinnamon workspaces.
2. **Assign apps.** Open **Applications**, pick a workspace, monitor and zone, choose the app, then save. If the app has no known window class, you can save the assignment and link an open window later.
3. **Show the grid on your desktop.** Choose **Desktop → Show the saved desktop grid**. It uses the saved layout on the active workspace. To edit the draft on the desktop instead, use **On screen**.

![Gridsnap zone editor: scaled screen with main, side and bottom zones, a zone list and name/key fields](site/assets/editor.png)

<!-- section: hotkeys -->
<a name="hotkeys"></a>

## Hotkeys

After saving the layout, run `python3 setup-hotkeys.py` from the checkout to install its bindings. The sample config uses **Super+Alt+1–4** to place a window and **Super+G** to show or hide the desktop grid.

[More shortcuts and the visual picker](docs/reference.md#hotkeys)

<!-- section: documentation -->
<a name="documentation"></a>

## Documentation

- [Tutorial](docs/tutorial.md) — first run, saved vs draft, placement and rollback.
- [Product and status](docs/product.md) — what is shipped and what is open.
- [Platforms](docs/platforms.md) — Cinnamon X11, Cinnamon Wayland and Hyprland.
- [Reference](docs/reference.md) — commands, `zones.conf`, files and exit codes.

## License

MIT — see [`LICENSE`](LICENSE). Copyright (c) 2026 metapeka <188594035+metapeka@users.noreply.github.com>.
