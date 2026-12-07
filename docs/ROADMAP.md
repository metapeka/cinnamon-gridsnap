# GridSnap — план развития

## Current delivery checklist

**Status on 2026-12-07.** In the candidate list, `[x]` means verified in an isolated
checkout, **not installed**. Installation and live acceptance have their own boxes.
This checklist is the current queue. The original roadmap below is historical.

### Installed and verified

- [x] **Installed source baseline:** `b042cd2`.
- [x] **Candidate verified:** ten patches, head `9a9a9b7`, reapplied to a clean `b042cd2`.
- [ ] **Candidate installed:** the ten patches are not in the working installation.

| Verified in candidate | Commit |
|---|---|
| Group layout workflows into one editor menu | `ac56834` |
| Record zone shortcuts from the editor | `da0741b` |
| Show snap guides and zone size during drag | `2ba4577` |
| Undo one completed zone gesture | `cefb942` |
| Edit the shared draft on the desktop | `d95f8a8` |
| Show the saved layout source beside the draft | `f8bd5be` |
| Add manual workspace startup recipes | `3075d7c` |
| Confirm a custom window class before replacing an assignment | `b32d12b` |
| Show active workspace and assignment counts on tabs | `70736d7` |
| Explain startup failures and retry placement in one zone without relaunching the app | `9a9a9b7` |

**Verification:** the original mode E gate was 6/7 (hidden GTK button); independent
recheck after the fix was 7/7 with the same gate. Full suite: 1,618 tests, 45 skipped,
no failures. Two additional report cases, eight existing GTK checks, and seven
private Muffin/Xvfb scenarios passed. A real desktop trial is still open.

### December 7 roadmap wave

Verified in the separate X11 candidate, **not deployed**:

- [x] Terminal resize increments; two real apps across two workspaces; repeat,
  opt-in hotkey in isolated Cinnamon, missing output, and a mid-launch switch.
- [x] P2 resource launch, with Nemo opening a folder and GHex opening a local
  file through their explicit desktop entries. HTTP(S) validation is unit-tested.
- [x] P3 one configured workspace at login, disabled by default. Independent
  X11 test started workspace 2 exactly once using a simulated logind identity.
- [x] P4 saved-shortcut overview, read-only CLI listing, and a
  [practical quick start](tutorial.md) in the candidate.
- [x] Local Debian package built without installing; no submission to Debian.

See the candidate's `docs/HANDOFF-2026-12-07-roadmap-candidate.md` for setup
and rollback. The launch/resize code, translations and onboarding tests are in
the candidate patch archive. The installed checkout still has the baseline.

### Still open

- [x] **P0 live spot check:** the active Cinnamon/X11 desktop resolved the
  same zones from a copy of the real layout. A disposable XTerm placed and
  repeated without duplicate windows. The live config was unchanged.
- [x] **P3 real logind check:** the one-shot entry point worked once with a
  temporary recipe, then suppressed a duplicate. Debian's traversal-only
  mode `0710` is accepted, with a private marker directory.
- [ ] **Rollout:** actual Cinnamon logout/login through Startup Applications
  and a trial with the owner's apps on both desktops. The spot check did not
  change workspaces, register hotkeys, or physically unplug a monitor.
  Installation remains separate.
- [ ] **Later:** prototype one Wayland compositor after X11 is stable; consider
  official Debian archive submission after the configuration interface stabilizes.
  An existing `.deb` build is not an archive submission.

P1 (failure reasons and retry for one zone) is already verified in the candidate,
not a new feature to implement again. Update this checklist after verification or
installation: record the date, commit, environment, and outcome. Keep detailed
wave history in [HANDOFF](../HANDOFF.md).

---

> **Note (wave 8).** The repository language is English now — see `AGENTS.md`. This file is still
> Russian and is translated as it is touched. The language inversion itself (English source, `ru`/`zh_CN`
> catalogs, an English man source) is merged in PR #51; what is still Russian and how it is translated is
> listed in `docs/HANDOFF-2026-11-22-lang-inversion.md`.

GridSnap сегодня: **визуальный редактор зон + раскладчик окон для Cinnamon/X11**. Зона — прямоугольник,
заданный в долях рабочей области; окно кладётся в зону по горячей клавише. Работает поверх muffin через
EWMH, компенсирует рамку окна (`_NET_FRAME_EXTENTS`), поэтому попадание — пиксель в пиксель.

Дальше — как из этого сделать полноценный продукт. Волны идут по возрастанию цены и отдачи; внутри волны
пункты примерно равнозначны.

## Что делаем дальше: порядок работ

Волны ниже — справочник по темам и цене. Работу берём сверху вниз по этому списку; номер — место в
очереди, а не номер волны. Пункт «горячие края и клавиши направлений» закрыт (PR #28, #29, #30):
тащишь окно за заголовок — сетка подсвечивает зону под курсором, отпускаешь — окно в ней (`zone-hotcorners`,
XI2 raw events, edge-tiling гасится только на время HUD); `move left/right/up/down` с настраиваемыми
сочетаниями в `[move]`. Пункт «сетка на рабочем столе» закрыт (PR #21, #23, #24, #25): секция
`[workspaces]` сопоставляет стол и профиль, демон берёт сетку по столу окна и делает reflow только на
видимом столе, `--workspace N|current|conf`, в редакторе — «Профили столов…». Пункт «мультимонитор и
переносы между экранами» закрыт (PR #15, #16, #18):
у монитора своя сетка секцией `[zones:<имя выхода>]`, редактор правит набор выбранного экрана,
`--monitor` и кнопки «применить на мониторе» кладут окно на другой экран, дымовой тест гоняется на двух
выходах; от него остался только HiDPI — он встал в очередь отдельным пунктом. Пункт «правила по
приложениям» закрыт (PR #33): секция `[ignore]` с теми же селекторами, что у `[rules]`, работает
одинаково в автоукладке демона, `arrange`/`stack`, явных `apply`/`move`/`undo` и пикере; окно, которое
пользователь вынес из зоны, больше туда само не возвращается — рамка укладки помнится в файле
состояния демона. Пункт «режим «только эта зона»» закрыт (PR #34): команда `focus [<зона>]` и
`gridsnap-ctl focus` кладут окно в зону, а остальные окна того же стола и монитора сворачиваются
(`WM_CHANGE_STATE`), повторный вызов разворачивает **только** свёрнутое режимом; без демона команда
работает разово, с демоном — сворачивает и окна, появившиеся уже в режиме. Клавиша — секция `[focus]`.
Пункт «вкладки и стопки внутри зоны» закрыт (PR #35): несколько окон одной зоны стоят на общей рамке,
сверху зоны — полоса с заголовками (клик и клавиша переключают), хозяин вкладок — демон, а полосу
рисует отдельный процесс; каскад и `--offset` убраны. Пункт «привязка профиля к монитору» закрыт
(PR #37): секция `[monitors]` сопоставляет имя выхода и профиль, зона ищется в профиле того экрана, где
окно (экран важнее стола), а `profile use-monitors` собирает активный конфиг и применяется автозапуском
при входе в сессию — экспорт/импорт JSON при этом уже был сделан раньше, и устаревшая отметка в хвостах
исправлена. Пункт «плагины/действия» закрыт (PR #38): секция `[action:<имя>]` описывает действие —
встроенное (`minimize-others`, `show-window`, `mirror`, `terminal`) или свою команду, которая получает
окно и зону (`GRIDSNAP_*` и подстановки `{zone}`/`{window}`/…), а клавишу ставит `setup-hotkeys.py`.

1. **Упаковка продукта.** Локализация (en, zh, ru), сайт и README с GIF — **сделано**. Документы и
   сайт: `README.md` — английский (главная), рядом `README.zh.md` и `README.ru.md`, сайт из `site/`
   публикуется GitHub Pages, демонстрация `site/assets/demo.gif` перезаписывается скриптом
   `tools/record-demo.sh`. Интерфейс локализован через gettext: строки в коде русские (язык
   исходника), каталоги `po/en.po` и `po/zh_CN.po` ложатся поверх, `ru*` даёт исходные строки, `zh*` —
   китайский, любая другая локаль — английский; `.mo` ставят `install.sh`, `make deb`, `debian/` и
   `PKGBUILD`, апплет Cinnamon — отдельный домен `gridsnap@metapeka`. Man-страницы сделаны (#12) и
   **переведены** (`zone-i18n`-волна 6): `po4a` собирает `en` и `zh_CN`, русская страница ставится
   копией источника, английская — язык по умолчанию, и все три ложатся по каталогам языков
   (`/usr/share/man/<язык>/man1/`). Восьмая страница — `gridsnap-hotcorners` со своим разделом про
   горячие края; релиз **0.2.0** помечен тегом `v0.2.0`. *(волна 3 + хвосты + волна 5 + волна 6 + волна 7)*
2. **DPI (HiDPI-масштаб)** — **сделано** (волна DPI, PR #44). Доли зон по-прежнему безразмерны, но считаются
   от **физической** рабочей области X: логическая область GDK умножается на масштаб монитора, а окна
   GTK (оверлей пикера, HUD, полоса вкладок) переводятся обратно в логические. Перевод единиц живёт в
   одном чистом `zone_units.py`. Дробный масштаб 1.5 решается растяжением выхода (там X и GTK и так в
   одних пикселях), смена масштаба на лету сбрасывает кэш демона. Держит дымовой сценарий
   `tests/smoke-dpi.sh` на `Xvfb` с `GDK_SCALE=2`; живое HiDPI-железо не проверено.
3. **Wayland-бэкенд.** Отдельный слой поверх `niri msg`/`hyprctl`/`swaymsg`; большой самостоятельный
   заход. *(волна 4)*
4. **Пакет в архив Debian.** ITP-баг, спонсор, ревью — только после
   стабилизации API. Умение собрать `.deb` уже есть, попадание в архив — нет. **Репозиторная часть
   готова:** лицензия объявлена (MIT), описание пакета и AUR-рецепт английские, `debian/watch`
   смотрит на теги, релиз `v0.2.0` даёт референсный tarball, `lintian` чист (кроме ожидаемого
   `initial-upload-closes-no-bugs`). Остались только внешние шаги — ITP, спонсор, ревью. *(волна 4 + волна 7)*

5. **Theme track — done.** The palette of the reference setup (43PR/dotfiles, MIT) is now GridSnap's
   own: one optional `theme.conf` beside `zones.conf` feeds the picker, the HUD, the tab strip and
   the editor; the editor builds it from the wallpaper (GdkPixbuf, no new dependency), the daemon
   keeps a generated file in step, and a generated GTK controls theme follows the same palette.
   Not portable and therefore not attempted: the QML shell (Quickshell needs Hyprland/Wayland) and
   the WM borders (`libmuffin` never reads metacity themes). Contract: `docs/specs/theme.md`.

Гигиена спек закрыта полностью: `zone-ipc`, `gridsnap-profiles`, `gridsnap-applet`, `zone-i18n`,
`zone_config`, `zone_picker_nav`, `zone-units` и `man-i18n` описаны в `docs/specs/` (есть у
tiler/daemon/reflow/picker/editor/hotkeys/launcher/actions/tabs). Висячих связей `spec_validate` не
находит.

## Хвосты из закрытых пунктов

То, что осознанно отложено при сдаче уже отмеченных `[x]` задач:

- [x] Меню «Профили» и индикатор текущей зоны в панели апплета — PR #22.
- [x] Экспорт/импорт профилей в JSON — `profile export`/`profile import` (сделано до волны привязки;
      устаревшая отметка исправлена). Галерея готовых раскладок **сделана** (PR #46): восемь сценариев в `gallery/*.conf` (зоны +
      клавиши + правила), выбор из редактора и командой `profile from-gallery <id>` — копией в профиль
      пользователя; ставится штатными списками поставки. Живой Wayland-сессии касаются три правки той
      же волны — они **не проверялись** ни на живой сессии, ни на вложенном стенде (решение владельца не
      заходить в Wayland): рецепт стенда — `docs/RESEARCH-wayland-recon.md`.
- [x] **Внешние подписки на события демона по сокету** — сделано (волна «подписки на события»). Команда `subscribe`
      переводит соединение в режим «только на чтение»: демон шлёт по строке JSON на событие
      (`window-appeared`, `window-closed`, `window-moved`, `focus-on`, `focus-off`), отписка — закрыть
      соединение. Переключения вкладок в поток не входят (решение владельца), медленного или
      оборванного подписчика демон отбрасывает, а не копит за него буфер. Смотреть поток глазами —
      `gridsnap-ctl watch`; поведение держит дымовой сценарий `tests/smoke-events.sh`. Заодно `arrange`
      при живом демоне делегирует ему укладку: демон обновляет свой трекер и шлёт `window-moved`, а
      история `undo` остаётся у раскладчика. Спеки — `zone-ipc`, `gridsnap-daemon`.
- [x] Man-страница для запускалок (снимает `no-manual-page` в `lintian`) — `man/`, PR #12.
- [x] **Перевод man-страниц** на английский и китайский. `man/gridsnap.1` — источник (русский),
      `po4a` собирает `en` и `zh_CN` в `man/build/<язык>/man1/`, русская страница ставится копией
      источника. Английская — язык по умолчанию (её получает `LANG=C`), русская и китайская — по
      каталогам языков. Китайской сборка ставит точки переноса (`tools/man-cjk.py`): groff не
      разрывает строку между иероглифами. См. `man-i18n`. *(волна 6)*
- [x] **`gridsnap-hotcorners` без man-страницы.** В `man/gridsnap.1` появился раздел про горячие
      края (что делает watcher перетаскивания, ключи `--no-hud`/`--dry-run`/`--verbose`, гашение
      `edge-tiling`), у команды — свой `.so`-псевдоним (восьмая страница), перечисления в тексте и в
      README приведены к семи командам. `lintian` про `no-manual-page` молчит. *(волна 7)*
- [x] Спеки `zone_ipc`, профилей и апплета в `docs/specs/` — `zone-ipc.md`, `profiles.md`, `applet.md`.

## Волна 0. Гигиена проекта (без новых фич)

- [x] **Тесты.** Есть `tests/smoke.sh` (Xvfb + muffin, «окно совпало с зоной») и юнит-тесты без X:
      парсер `zones.conf`, раскладка, геометрия редактора (`tests/test_zone_geom.py` — перемещение, resize,
      прилипание, границы) после выноса расчётов в чистый `zone_geom.py`.
- [x] **CI.** `.github/workflows/ci.yml`: `python3 -m compileall` + юнит-тесты (без X) и дымовой тест
      (Xvfb + muffin) на Ubuntu.
- [x] **Конфиг в XDG.** `~/.config/gridsnap/zones.conf` (с учётом `XDG_CONFIG_HOME`), а при его
      отсутствии — `zones.conf` рядом с кодом (совместимость); `--conf` остаётся.
- [x] **CLI и API.** Единые `--help`/`--version`, коды возврата и внятные сообщения об ошибках;
      отдельная функция `apply_zone(window, rect)` без глобального состояния (плюс чистая `client_size`) —
      под тесты и будущий демон.
- [x] **Пакетирование.** «Установка для себя» (`install-launcher.sh`, `install-daemon.sh`) и
      «установка пакетом» разведены. Собраны релизный `.tar.gz` с кодом и `install.sh` (префикс, по
      умолчанию `~/.local`; ярлык по желанию), `deb` через штатный `dpkg-deb` (без debhelper: код в
      `/usr/lib/gridsnap`, запускалки `gridsnap-tiler`/`gridsnap-daemon`/`gridsnap-editor`/`setup-hotkeys`
      в `/usr/bin`, `.desktop` и иконки в `/usr/share`) и AUR-рецепт `PKGBUILD`. Всё собирается `Makefile`
      (`make tarball`, `make deb`, `make aur`), версия — из `VERSION` в `zone-tiler.py`/`zone-daemon.py`.
      Раздел README «Установка» описывает оба пути.
- [x] **Штатный пакет Debian.** Каталог `debian/` (`control`, `rules`, `changelog`, `copyright`,
      `install`, `source/format`) собирает тот же пакет настоящим инструментарием Debian:
      `dpkg-buildpackage -b -us -uc` (debhelper compat 13 + `dh-exec` для переименования иконок).
      `debian/install` раскладывает код в `/usr/lib/gridsnap`, запускалки в `/usr/bin`, ярлык и иконки
      в `/usr/share` — ровно как `make deb`. `lintian` без ошибок (остаются только `no-manual-page`
      и `initial-upload-closes-no-bugs`). См. README, «Установка → Пакетом».

## Волна 1. От зон к тайлингу (то, за чем люди уходят в i3)

- [x] **Автоукладка новых окон.** Правила «класс/заголовок → зона» (аналог `assign` в i3):
      Chrome → `main`, Telegram → `top-right`. Окно появляется — само встаёт в зону.
- [x] **Реакция на закрытие.** Если окно ушло, окна из соседних зон «подтягиваются» (по желанию:
      режим `reflow` — соседи расширяются, как в динамическом тайлинге).
  - [x] Восстанавливать расширенную соседнюю зону, когда новое окно встаёт в освобождённую
        (возврат по записи `filled`; каскад, как и раньше, не делаем).
  - [x] Демон: учитывать несколько мониторов (монитор окна по центру, reflow в его пределах).
- [x] **Раскладка одной командой.** «Разложить все окна по зонам» (`zone-tiler.py arrange` — по правилам
      `[rules]`, по порядку окон или смешанно), «собрать всё в одну зону стопкой» (`zone-tiler.py stack
      <зона>`) и «вернуть как было» (`zone-tiler.py undo`).
- [x] **Undo раскладок.** История применённых зон на окно — то, чего нет ни в i3, ни в FancyZones.
      Персистентна (`~/.local/state/gridsnap/history.json`), до 20 операций, ключ — XID с защитой от
      переиспользования; см. `docs/specs/zone-tiler.md`.

## Волна 2. Гибрид: взять лучшее из i3, не теряя Cinnamon

- [x] **Визуальный выбор зоны** (как gTile): `Super+Z` → сетка с подсветкой → стрелки → `Enter` —
      вложить. Полезно, когда хоткеев на все зоны не хватает. Сделан `zone-picker.py`: оверлей на рабочую
      область монитора, зона под курсором/выделением, стрелки/`Enter`/`Esc`, `--shot`, `--dry-run`, `--conf`;
      чистая навигация — в `zone_picker_nav.py` (без GTK/X), покрыта `tests/test_picker_nav.py`; применение —
      через `zone-tiler.apply_zone`/`Grid.rect`; дымовой сценарий — `tests/smoke-picker.sh` (Xvfb + muffin).
      Сочетание `Super+Z` заводится в Cinnamon вручную, как завести — в README.
- [x] **Вкладки и стопки внутри зоны.** Несколько окон в одной зоне — вкладками: окна стоят на общей
      рамке (зона минус полоса), сверху зоны полоса с заголовками, клик по вкладке и клавиша `[tabs] key`
      переключают (`zone-tiler.py tabs-next`), хозяин вкладок — демон, полосу рисует `zone-tabstrip.py`.
      Каскад и `--offset` убраны; PR #35.
- [x] **Зоны на каждый рабочий стол Cinnamon** — секция `[workspaces]` сопоставляет стол и профиль;
      демон берёт сетку по столу окна и делает reflow только на видимом столе, `--workspace N|current|conf`,
      в редакторе — «Профили столов…» (PR #21, #23, #25).
- [x] **Переносы между мониторами.** «Отправить окно в зону `main` монитора 2»: `--monitor` принимает имя
      выхода или номер, в редакторе — кнопки «применить на мониторе» (PR #15, #16).
- [x] **Режим «только эта зона».** Окно в зону, остальные сворачиваются — быстрый фокус-режим
      (PR #34): `focus` в раскладчике, командой демона и клавишей из `[focus]`.

## Волна 3. Продукт

- [x] **Профили раскладок.** Набор зон + правил + клавиш как профиль («работа», «кино», «стрим») в
      `~/.config/gridsnap/templates/*.conf`, активация `zone-tiler.py profile use <имя>` (перекладывает
      `[zones]`/`[rules]`/`[keys]` в активный `zones.conf`, `[grid]`/`[daemon]` не трогает), переключение
      одной клавишей — штатным пользовательским сочетанием Cinnamon. Экспорт/импорт JSON и галерея
      готовых — отдельные улучшения; привязка «монитор → профиль» — ниже.
- [x] **Свои шаблоны раскладок.** Создать и сохранить собственный профиль прямо из редактора — своя
      галерея, а не только встроенные: имя, набор зон (и правила/клавиши); выбор профиля в меню
      «Профили» грузит его в холст черновиком (сохраняется `Ctrl+S`). Экспорт/импорт остаётся.
- [x] **Апплет Cinnamon.** Панельный апплет `contrib/applet/gridsnap@metapeka/`: иконка и надпись
      в панели, меню по левому и правому клику — открыть редактор, применить сочетания, список зон
      (`apply` по клику), сводка рабочих областей, `arrange` и `undo`. Тонкая обёртка над уже
      готовым CLI, своей логики не дублирует; каталог GridSnap — из настройки апплета.
      См. `contrib/applet/README.md`. Меню «Профили» и индикатор текущей зоны в панели — сделаны (#22).
- [x] **Горячие углы и края с HUD.** Перетаскивание окна подсвечивает сетку и зону под курсором, отпускание —
      вкладывает (`zone-hotcorners`, XI2 raw events, `edge-tiling` гасится только на время HUD). Плюс
      `move left/right/up/down` для переброса окна в соседнюю зону — PR #28, #29, #30.
- [x] **Мультимонитор.** Зоны на каждый монитор (`[zones:<имя выхода>]`), независимые сетки, переключатель
      монитора в редакторе, переносы окон между экранами, дымовой тест на двух Xvfb-выходах (PR #15, #16, #18).
- [x] **DPI (HiDPI-масштаб).** Доли зоны — доля **физической** рабочей области, той, что видит X, а не
      логической, которую отдаёт GDK: при `GDK_SCALE=2` сетка больше не «съезжает», а редактор, пикер и
      раскладчик дают одну рамку. Единицы переводит чистый `zone_units.py`, окна GTK (оверлей пикера, HUD,
      полоса вкладок) — в логических пикселях, смена масштаба на лету сбрасывает кэш демона. Проверка —
      `tests/smoke-dpi.sh` (свой Xvfb с `GDK_SCALE=2`), без HiDPI-железа. PR #44.
- [x] **Какой шаблон на каком мониторе.** Секция `[monitors]` (выход → профиль) и команда
      `profile use-monitors`; зона ищется в профиле того экрана, где окно (экран важнее стола),
      привязка задаётся в редакторе и применяется автозапуском — PR #37.
- [x] **Сайт и README с GIF.** README на трёх языках (английский — главная страница, китайский
      упрощённый, русский), сайт из `site/` (три самостоятельных HTML) публикуется GitHub Pages,
      демонстрация `site/assets/demo.gif` перезаписывается одной командой `tools/record-demo.sh`.
- [x] **Локализация интерфейса** (en, zh, ru) — gettext: строки остаются русскими (язык исходника),
      рядом каталоги `po/en.po` и `po/zh_CN.po`, локаль `ru*` → русский, `zh*` → китайский, любая
      другая (и неизвестная) → английский; `GRIDSNAP_LANG` перекрывает всё, запуск из чекаута сборки
      не требует. Полноту каталогов и обёрнутость строк держат тесты, `.mo` ставят все пути установки,
      апплет — отдельным доменом. См. `zone-i18n`; демонстрация после локализации перезаписана.

## Волна 4. Экосистема

- [x] **Демон + IPC.** Демон поднимает локальный UNIX-сокет
      (`$XDG_RUNTIME_DIR/gridsnap/daemon.sock`, права 0600, флаги `--socket`/`--no-socket`) и принимает
      JSON-команды `status`/`apply`/`focus`/`subscribe`/`arrange`/`reload`/`quit`; клиент —
      `gridsnap-ctl` (`status`, `apply <зона>`, `focus`, `reload`, `quit`, `watch`). Кадрирование,
      диспетчер и рассылка событий вынесены в чистый `zone_ipc.py` (без X/GTK), поэтому покрыты
      юнит-тестами; горячие клавиши по-прежнему запускают `zone-tiler.py` отдельным процессом. События
      наружу — подписка на окна и режим «только эта зона» (волна «подписки на события», см. хвост про внешние подписки).
- [x] **Плагины/действия.** API: действие получает окно и зону и делает что угодно — секция
      `[action:<имя>]` с встроенными (`minimize-others`, `show-window`, `mirror`, `terminal`) и своими
      командами, сочетание на действие ставит `setup-hotkeys.py` — PR #38.
- [x] **Правила по приложениям.** Чёрный список («не трогать диалоги и splash»), особые случаи,
      «окно, вышедшее из зоны, не возвращается» — секция `[ignore]`, общий предикат `window_excluded` в
      демоне/`arrange`/пикере, память об укладках в `$XDG_STATE_HOME/gridsnap/placed.json` (PR #33).
- [ ] **Wayland-бэкенд (отдельный слой).** Пункт переформулирован волной «шов + разведка» (22.11).
      Разведка по документации (20.11) целилась в **niri** — а это не наша аудитория: человек на
      Cinnamon его не ставит. Реальный риск другой — **Wayland-сессия самого Cinnamon** (Cinnamon 6.8 /
      Linux Mint 23, выход ~Рождество 2026: проект перестаёт считать её экспериментальной, X11 остаётся и
      остаётся сессией по умолчанию). Там оконный слой — **muffin** (mutter 6.4) в роли Wayland-
      композитора, и публичного IPC уровня `niri msg` у него нет. Поэтому порядок теперь такой: сначала
      **шов оконного слоя** (`window_backend.py` — все обращения к X11/EWMH в одном месте, без смены
      поведения), затем **разведка замером** под `muffin --wayland --nested` — она и выполнена волной
      «шов + разведка» (22.11), сырой вывод — в передаче `docs/HANDOFF-2026-11-22-window-seam.md`.
      **Замер (вложенный muffin-Wayland): наш нынешний путь работает — muffin в Wayland-режиме
      остаётся полноценным EWMH-WM для Xwayland-окон.** На месте весь нужный `_NET_SUPPORTED`:
      `_NET_MOVERESIZE_WINDOW` (включая `--verify`), `_NET_WM_STATE_MAXIMIZED_*` с восстановлением
      геометрии, `_NET_WM_DESKTOP`, `_NET_ACTIVE_WINDOW`, чтение `_NET_CLIENT_LIST`/`_NET_FRAME_EXTENTS`/
      `_NET_WORKAREA`, мониторы через xrandr, окно типа DOCK (оверлей пикера и HUD) выше клиентов,
      X11-граб клавиатуры — всё слушается. То есть работают ~90% кода, и полноценный второй бэкенд для
      X11-окон не нужен: нужны три правки (по важности), и первые две уже сданы волной
      «совместимость Wayland» (22.11, коммит `5c8d79c`; правка 3 решена иначе — см. ниже):
      1. ~~**`_NET_CURRENT_DESKTOP` не публикуется при старте Wayland-сессии**~~ — **сделано**:
         стол читается через `current_workspace_or_first()` («свойство есть → оно; свойства нет, а X
         отвечает → 0; X не отвечает → «стол неизвестен»»), поэтому `focus` и демон больше не падают
         на старте сессии.
      2. ~~**GDK в Wayland-сессии по умолчанию настроен на wayland-бэкенд**~~ — **сделано**:
         `window_backend.prefer_x11_gdk()` ставит `GDK_BACKEND=x11` через `setdefault` и вызывается
         в чтении мониторов и до инициализации GTK в пикере, HUD и полосе вкладок.
      3. **Окно, уехавшее на другой стол, становится `WM_STATE=Iconic`** — **сделано самим устройством
         кода, отдельного предиката нет**: `_focus_restore` группирует окна по столу из записи и
         переключает стол перед разворачиванием каждой группы, а `window_iconic` в докстринге
         `window_backend` описывает оба значения `Iconic`. Помощник `window_on_other_desktop()` (был
         заведён этой волной, но ни одним вызовом не связан) удалён: лишний вопрос по `xprop` на каждое
         окно ничего не менял в поведении.
      Замер 26.11 подтвердил, что различие обязательное и на X11: `xdotool set_desktop_for_window`
      переводит `WM_STATE` в `Iconic`, а возврат на этот стол — обратно в `Normal`.
      Плюс требование к окружению: без пакета `xwayland` Wayland-сессия muffin не даёт X-слоя вообще — наш
      путь тогда не работает совсем (на Linux Mint xwayland есть).
      **Чего на Wayland не будет ни при каких правках:** для **Wayland-нативных** клиентов X-путь не
      работает в принципе — у muffin нет ни `wlr-foreign-toplevel-management`, ни `wlr-layer-shell`, а
      публичного IPC про окна нет вовсе (`org.cinnamon.Muffin.DisplayConfig` — только мониторы,
      `IdleMonitor` — только бездействие). Единственный официальный способ двигать все окна, включая
      Wayland-нативные, — **расширение Cinnamon** (JS внутри процесса композитора,
      `Meta.Window.move_resize_frame()`). Слой-шелл для оверлея при этом не нужен: Xwayland-DOCK-окно уже
      рисуется выше клиентов (измерено). Также без замера известно: компенсации `_NET_FRAME_EXTENTS` на
      Wayland-нативных окнах не будет (рамку держит клиент/композитор), горячих углов/краёв с HUD и
      стартового выделения зоны под курсором в пикере тоже (глобальной позиции курсора не отдаёт никто),
      регистрация хоткеев через `gsettings` заменяется файлом композитора, а масштаб становится
      per-output и дробным — сегодняшняя модель «доля физической рабочей области» (PR #44) там требует
      пересмотра. **Осталось невыясненным:** живая сессия на железе (анимации, перезапуск Xwayland при
      смене масштаба), панель Cinnamon как Wayland-клиент и её струт, несколько мониторов и дробный
      масштаб.
- [ ] **Пакет в Debian** (после стабилизации) — как у любого уважающего себя инструмента.
  - Собирается штатным `debian/` (`dpkg-buildpackage`), но до архива Debian ещё далеко: нужны
    ITP-баг, спонсор и ревью. Лицензия объявлена (MIT) в волне 7, линтняк чист, референсный tarball есть —
    пункт остаётся открытым только про **попадание в архив**, а не про умение собрать `.deb`.

## Чего не делаем (anti-goals)

- свой композитор или оконный менеджер — GridSnap живёт поверх muffin и не борется с ним;
- замена отпечатка браузера, антидетект, ZennoPoster-подобная автоматизация;
- Windows-порт (там есть FancyZones) — цель именно Linux/Cinnamon;
- переписывание на другой язык ради моды: Python + PyGObject уже работает и хватает.
