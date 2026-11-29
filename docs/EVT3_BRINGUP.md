# EVT3 — bring-up: первая загрузка (runbook)

Цель EVT3 — довести ядро 16 до загрузки и классифицировать каждый сбой. Первый результат,
который считается успехом: **ядро печатает Darwin version и падает** (скорее всего на root
device) — это и есть «первый бут iOS 16».

## Важно: что Halcyon НЕ делает

Halcyon не содержит эксплойта и загрузчика. checkm8 и pongoOS — **внешние** инструменты,
ты ставишь их сам на macOS. Halcyon готовит входы (dt-merge, trustcache) и разбирает выход
(`boot-monitor`, `panic`).

## Стенд (внешнее, поставить на Mac)

- **checkm8** — `gaster` (github.com/0x7ff/gaster) или `ipwndfu`: вводит A10 в pwned-DFU.
- **pongoOS** — среда после checkm8. Канон: **github.com/checkra1n/pongoOS** (собрать `Pongo.bin`).
  Проще всего на A10 — **Achilles** (github.com/alfiecg24/Achilles): checkm8 + «Boot PongoOS»,
  iPhone 7 (A10) протестирован. Либо сам `checkra1n -k Pongo.bin`.
- **pongoterm** — общение с Pongo-шеллом по USB (загрузка модулей/образов).
- **загрузчик кастомного образа** — шлёт kernelcache + DeviceTree + ramdisk и грузится. Это
  отдельная и более сложная часть; референс — экосистема **turdus_m3rula** (tethered restore/boot
  на checkm8-устройствах, её кредитует yigitzra1n). Для чистого RAM-boot ядра — команды Pongo-шелла.

Оговорки: модуль pongoOS `kextload` (вставка kext на загрузке) работает только с kernelcache
НОВОГО формата и только 1 kext — наши A10-ядра старого prelink (MH_EXECUTE), так что он,
вероятно, не подойдёт. Инструкции в интернете старые (~3 года) — сверяй upstream README.

> Собирается это нативно на твоём Хакинтоше (Intel + macOS). USB-маппинг к DFU должен быть
> стабилен — см. предупреждение в `MACOS_SETUP`/заметке про Хакинтош.

## Безопасность первого бута

Первые попытки — **RAM-boot, во флеш ничего не пишем** (идея из HakiOS). Это значит:
- риск кирпича минимальный: выключил-включил → снова сток 15.6.1;
- APFS/bootchain на устройстве не трогаем, это уже персистентная установка (позже).

Страховка на крайний случай: `halcyon restore ipsw/iPhone_5.5_P3_15.8.8_19H422_Restore.ipsw`
(подписанная 15.8.8 у тебя есть и цела).

## Две вехи (важно)

- **Веха A — pongoOS на устройстве.** Достижима одним **Achilles** (`-p -S -V`): checkm8 +
  загрузка pongoOS на реальном D11, serial-лог. Доказывает, что цепочка работает на железе.
  `Achilles -T` — интерактивный pongo-шелл для изучения команд.
- **Веха B — загрузка НАШЕГО ядра 16.** Achilles этого не делает (его `-K/-R/-O` джейлбрейкают
  установленную систему, `-k` меняет только образ pongoOS). Нужен загрузчик поверх pongo-шелла,
  который шлёт kernelcache + DeviceTree + ramdisk и бутит XNU (turdus_m3rula-уровень).

`scripts/boot.sh` с `ACHILLES=...` сразу делает Веху A; Веху B включает `PONGO_LOADER=...`.

## Скрипт-помощник

`scripts/boot.sh` проходит все шаги ниже с подсказками: проверяет окружение, собирает входы
(извлекает kernelcache, мёржит DeviceTree), проверяет наличие внешнего стенда и, если его нет,
печатает что поставить и останавливается (ничего не флешит). Когда стенд есть:

```bash
source .venv/bin/activate
GASTER=/path/to/gaster PONGO_LOADER='loader --kc {kc} --dt {dt} --rd {rd}' scripts/boot.sh
```

Ручной порядок (то же самое):

1. **DFU.** Vol− + Side ~8 c, отпустить Side, держать Vol− ещё ~5 c.
2. **Проверка:** `python3 -m halcyon device` → `mode: dfu`, `target: YES` (`iPhone9,4`/`d111ap`).
3. **checkm8:** запустить `gaster pwn` (по докам инструмента) → pwned-DFU.
4. **pongoOS:** загрузить pongoOS (по докам checkra1n/pongoOS), получить USB-консоль.
5. **Собрать входы Halcyon** (EVT2, пока частично):
   - DeviceTree: `halcyon dt merge --base <DT_D111_15> --recipe profiles/dt-d111-ios16.json --im4p -o dt.im4p`
   - trustcache: `halcyon trustcache build --macho <подписанные_бинарники> -o tc.img4`
   - kernelcache 16 (+ патчи/релинк — по мере готовности EVT2).
6. **Загрузить** kernelcache + dt.im4p + ramdisk через загрузчик в pongoOS, boot-args:
   `-v debug=0x8 serial=3 sepfw-load-at-boot=0 rd=md0`.
7. **Снять лог и классифицировать.** Вывод pongoOS/ядра по USB влить в boot-monitor:

   ```bash
   <консоль_pongoOS> | python3 -m halcyon boot-monitor -v
   ```
   либо сохранить в файл и `halcyon boot-monitor --file boot.log -v`.
   Паники на диске (если дойдёт): `halcyon panic <panic-full.ips>`.

## Чего ждать и как читать

- Дошли до `Darwin Kernel Version` и паника `rootdev` → ядро стартовало, нет RootFS (ожидаемо
  без шага 5-rootfs). Это **первый бут**. Пример такого лога — `docs/samples/verbose-boot-example.log`.
- `sep` паника → добавить/проверить `sepfw-load-at-boot=0` и SEP-less флаги DeviceTree.
- `codesign`/AMFI kill → нужны AMFI-послабления (обычно модуль pongoOS) и trustcache.
- `boot-monitor` сам разложит сбой по этапам (iboot→kernel→bsd→launchd→ui) и назовёт стенку.

## Результат первого прогона (на реальном D111)

Веха A пройдена: `Achilles -p` → `Device is now in PongoOS` на `iPhone9,4 / d111ap`,
pongoOS 2.6.2, `Apple A10 (T8010)`. Подтверждено на железе:
- **`/send FILE`** работает (загрузка по USB есть);
- **`lsdev` совпал с картой EVT1**: `multi-touch`@spi2, `mesa`@spi3, `wlan`@uart4,
  `bluetooth`@uart1, `stockholm`@uart3, `gps`@uart2, `mipi-dsim→lcd`, `homer`@uart7,
  аудио `maggie-arc`/`audio-codec`@spi1 — наш анализ DeviceTree верен.

Стена Вехи B (точно): в стоковом pongo-шелле **нет команды залить свой kernelcache** —
`bootx` грузит ядро, которое iBoot загрузил из установленной 15.x. Команды загрузки
(`bootx`, `ramdisk`, `modload`, `bootr`) есть, но замена ядра на наше 16 требует либо
**пого-модуля turdus_m3rula** (modload → подмена kernelcache / boot кастомного образа),
либо **персистентной установки** 16 (RootFS+bootchain записать через turdus, iBoot грузит 16).
Стоковым pongo за один раз 16 не загрузить — это архитектура, не недоработка.

## Цикл EVT3

загрузил → `boot-monitor`/`panic` классифицировал → правка (DeviceTree-рецепт, патчи ядра,
релинк kext, rootfs) → снова. Категория релинка B/C выясняется именно здесь (статически из
prelink-ядер не читается — см. `EVT1_FINDINGS.md`).
