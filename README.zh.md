# GridSnap：Cinnamon 窗口网格

[English](README.md) · **简体中文** · [Русский](README.ru.md)

为每个工作区绘制网格、为区域分配应用，并用快捷键放置窗口。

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

1. **绘制区域。** 双击空白画布添加区域，拖动区域或其边缘调整位置或大小，然后**保存**。编辑器中的工作区选项只切换编辑对象，不切换 Cinnamon 工作区。
2. **分配应用。** 在**应用**中选择工作区、显示器、区域和应用，然后保存。如果窗口类未知，可以先保存分配，以后再关联已打开的窗口。
3. **在桌面显示网格。** 选择**桌面 → 显示已保存的桌面网格**，查看当前工作区的已保存布局。要在桌面编辑草稿，请选择**屏幕上**。

![Gridsnap 区域编辑器：按比例显示的屏幕，包含 main、side 和 bottom 三个区域，以及区域列表和名称/按键输入框](site/assets/editor.png)

<!-- section: hotkeys -->
<a name="hotkeys"></a>

## 快捷键

保存布局后，在项目目录运行 `python3 setup-hotkeys.py` 以安装快捷键。示例配置中，**Super+Alt+1–4** 用于放置窗口，**Super+G** 用于显示或隐藏桌面网格。

[更多快捷键与可视区域选择器](docs/reference.zh.md#hotkeys)

<!-- section: documentation -->
<a name="documentation"></a>

## 文档

- [教程](docs/tutorial.md) —— 首次运行、已保存与草稿、放置与回滚（英文）。
- [产品与计划状态](docs/product.md) —— 已交付与未完成（英文）。
- [平台](docs/platforms.md) —— Cinnamon X11、Cinnamon Wayland 与 Hyprland（英文）。
- [参考](docs/reference.zh.md) —— 命令、`zones.conf`、文件与退出码。
- Man 手册：`man gridsnap`、`man gridsnap-tiler`、`man gridsnap-editor`。

## 许可证

MIT —— 见 [`LICENSE`](LICENSE)。Copyright (c) 2026 metapeka
<188594035+metapeka@users.noreply.github.com>。
