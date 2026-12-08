# GridSnap для Cinnamon

[English](README.md) · [简体中文](README.zh.md) · **Русский**

Настраивайте сетку для каждого рабочего стола, назначайте приложения зонам и размещайте окна по хоткею.

**Поддерживается Cinnamon на X11. Wayland пока не поддерживается.**

[**Установка**](#install) · [**Быстрый старт**](#quick-start) · [**Горячие клавиши**](#hotkeys) · [**Документация**](#documentation)

<!-- section: install -->
<a name="install"></a>

## Установка

Опубликованные версии есть в [Releases](https://github.com/metapeka/cinnamon-gridsnap/releases). Чтобы попробовать приложение из исходников, запустите установку ярлыка из папки проекта:

```bash
./install-launcher.sh
```

На Debian для редактора нужны Python 3, PyGObject (GTK 3), libX11 и xprop. Затем откройте **GridSnap** в меню Cinnamon.

<details>
<summary>Собрать локальный пакет (необязательно)</summary>

```bash
make deb
make tarball
```

Нужны `make`, `dpkg-deb`, `gettext` и `po4a`.
</details>

<!-- section: quick-start -->
<a name="quick-start"></a>

## Быстрый старт

1. **Нарисуйте зоны.** Двойной щелчок добавляет зону. Перетащите её или потяните за край, затем нажмите **Сохранить**. Переключатель в GridSnap меняет редактируемый стол, не переключая Cinnamon.
2. **Назначьте приложения.** В **Приложениях** выберите стол, монитор, зону и приложение, затем сохраните. Если класс окна неизвестен, назначение можно сохранить и позже привязать к открытому окну.
3. **Покажите сетку на рабочем столе.** Выберите **Рабочий стол → Показать сохранённую сетку**. Это сетка активного стола. Чтобы редактировать черновик вживую, нажмите **На экране**.

![Редактор зон Gridsnap: экран в масштабе с зонами main, side и bottom, список зон и поля имени и клавиши](site/assets/editor.png)

<!-- section: hotkeys -->
<a name="hotkeys"></a>

## Горячие клавиши

После сохранения раскладки запустите `python3 setup-hotkeys.py` из папки проекта. В примере настроек **Super+Alt+1–4** размещают окно по зонам, а **Super+G** показывает или скрывает сетку.

[Все сочетания и визуальный выбор зоны](docs/reference.ru.md#hotkeys)

<!-- section: documentation -->
<a name="documentation"></a>

## Документация

- [Учебник](docs/tutorial.md) — первый запуск, сохранённое и черновик, размещение и откат (англ.).
- [Продукт и состояние плана](docs/product.md) — что уже есть и что открыто (англ.).
- [Платформы](docs/platforms.md) — Cinnamon X11, Cinnamon Wayland и Hyprland (англ.).
- [Справочник](docs/reference.ru.md) — команды, `zones.conf`, файлы и коды выхода.
- Man-страницы: `man gridsnap`, `man gridsnap-tiler`, `man gridsnap-editor`.

## Лицензия

MIT — см. [`LICENSE`](LICENSE). Copyright (c) 2026 metapeka
<188594035+metapeka@users.noreply.github.com>.
