# <img src="icons/gridsnap-256.png" width="64" height="64" alt=""> GridSnap：Cinnamon 窗口网格

[English](README.md) · **简体中文** · [Русский](README.ru.md)

在 Cinnamon 中绘制窗口网格，将布局保存为方案，并用快捷键把窗口放入指定区域。

**仅支持 Cinnamon X11，暂不支持 Wayland。**

[**安装**](#install) · [**快速开始**](#quick-start) · [**快捷键**](#hotkeys) · [**文档**](#documentation)

<!-- section: install -->
<a name="install"></a>

## 安装

请前往 [Releases](https://github.com/metapeka/cinnamon-gridsnap/releases) 查看已发布版本。要从源码试用，请在项目目录中安装启动器：

```bash
./install-launcher.sh
```

在 Debian 上，编辑器需要 Python 3、PyGObject（GTK 3）、libX11 和 xprop。安装后从 Cinnamon 菜单打开 **GridSnap**。

<details>
<summary>构建本地软件包（可选）</summary>

```bash
make deb
make tarball
```

需要 `make`、`dpkg-deb`、`gettext` 和 `po4a`。
</details>

<!-- section: quick-start -->
<a name="quick-start"></a>

## 快速开始

1. **绘制区域。** 双击画布添加区域，也可以从模板开始。拖动区域或其边缘可以移动和调整大小。
2. **保存布局。** 点击**保存**应用布局，或打开**方案**保留一份命名副本。
3. **在桌面显示网格。** 选择 **… → 放置 → 在桌面上显示区域**，即可在窗口上方查看已保存的布局。

![Gridsnap 区域编辑器：按比例显示的屏幕，包含 main、side 和 bottom 三个区域，以及区域列表和名称/按键输入框](site/assets/editor.png)

<!-- section: hotkeys -->
<a name="hotkeys"></a>

## 快捷键

保存布局后，在项目目录运行 `python3 setup-hotkeys.py` 以安装快捷键。示例配置中，**Super+Alt+1–4** 用于放置窗口，**Super+G** 用于显示或隐藏桌面网格。

[更多快捷键与可视区域选择器](docs/reference.zh.md#hotkeys)

<!-- section: documentation -->
<a name="documentation"></a>

## 文档

- [排查问题](docs/reference.zh.md#troubleshooting) —— 窗口未落入指定区域时该检查什么。
- [产品与计划状态](docs/product.md) —— 已交付与未完成（英文）。
- [平台](docs/platforms.md) —— Cinnamon X11、Cinnamon Wayland 与 Hyprland（英文）。
- [参考](docs/reference.zh.md) —— 命令、`zones.conf`、文件与退出码。
- Man 手册：`man gridsnap`、`man gridsnap-tiler`、`man gridsnap-editor`。

## 许可证

MIT —— 见 [`LICENSE`](LICENSE)。Copyright (c) 2026 metapeka
<188594035+metapeka@users.noreply.github.com>。
