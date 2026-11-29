# Архитектура загрузки (как yigitzra1n грузит кастомный iOS 16)

Разобрано по скриптам yigitzra1n (A9 / n71, MIT). Это карта того, что нам нужно повторить для
D111 / A10. Загрузочный движок — **turdus merula**, встроенный как `build/engine/bin/engine_*`
(yigitzra1n переименовывает `turdus*` → `yigitzra1n` в выводе). turdus поддерживает A9 и A10.

## Механизм загрузки (ключевое)

Кастомные ядро/DeviceTree/RootFS **не шлются в pongo по `/send`** — они лежат в каталоге
`hybrid_ipsw`, который `engine_boot` грузит tethered по захваченному SHC-блоку. Пого-модули потом
патчат и бутят.

1. **Захват SHC-блока** (один раз, из DFU, по стоковой 15.8.8):
   `engine_restore -y --get-shcblock <15.8.8.ipsw>` → блок в `build/engine/block/`
2. **Tethered-boot:**
   `engine_boot -y -z -o --allow-unsupport --load-shcblock <block> <hybrid_ipsw_dir>`
   поднимает turdus-pongoOS, ждёт «Found PongoOS device», глушит движок (pongoOS остаётся).
3. **По USB (libusb: control 0x21,1 размер + bulk OUT 0x02; команды control 0x21,3; чтение 0xA1,1):**
   ```
   modload hw_init_probe.bin
   bootlogo
   hwinit enable
   modload mod_9.bin        ; sep xargsadd <boot-args>      # SEP / boot-args
   modload mod_5.bin        ; tethered_flags 1 ; kpf-tethered ; xfb   # KPF
   bootux
   ```
4. **boot-args (verbose):** `rd=disk0s1s1 -v wlan.dk=0 v3.internal=1 wlan.factory=1 skipFWValidation=1`
   (SSH-ramdisk вариант: `rd=md0 -v wdt=-1`).

USB устройства turdus-pongoOS: `0x05AC:0x4141`.

## turdusra1n — реальные флаги (v1.3), важно для A10

У нас turdus_m3rula v1.3. ВАЖНО: захват блока (`-g/--get-block`, `-C/--load-shcblock`,
`-P/--load-pteblock`) и SEPROM-гонка — это **A9(X) only**. **A10(X) идёт иначе:**

```
./turdusra1n -t <iBoot.img4> -i <sep.img4> -p <sep.im4p>     # tethered-boot A10
```
Полезные флаги: `-k`/`--override-pongo`, `-K`/`--override-kpf` (подсунуть свои pongo/KPF-модули),
`-e`/`--extra-bootargs`, `-V` verbose, `-S` sigcheck-patch. Безопасные частичные режимы:
`-D` (pwned DFU), `-E` (выход после загрузки pongo), `-X` (только SEP-эксплойт, выход),
`-x` (SEP + патч ядра, без бута). USB pongo у turdus: `0x05AC:0x4141`.

Значит для D111 нам нужны **iBoot.img4 + sep.img4 + sep.im4p** (из прошивки, персонализованные),
а свои патчи ядра/модули подаём через `-K`/`-k`. Это и есть A10-примитив, который yigitzra1n
(A9) оборачивает своим `engine_boot`. Каталог `image4/` в архиве turdus может содержать образцы —
проверить `ls image4 block`, `cat hash.txt`.

## Полный рецепт A10 (D111) — подтверждено на устройстве

checkm8 через turdus **работает на D111** (проверено: `turdusra1n -D` → pwned DFU). `image4/` и
`block/` в архиве пустые — iBoot.img4/sep подаём мы.

**Установка (запись в NAND, tethered, неподдерживаемая версия):**
```
turdus_merula -o --allow-unsupport [--override-kpf <kpf>] [--override-pongo <pongo>] <hybrid_ipsw_dir>
```
- `-o/--tethered` — без своего SHSH (последний подписанный + checkm8 на каждом бусте);
- `--allow-unsupport` — разрешить неподдерживаемую версию (16 на iPhone 7 Plus);
- `PATH` = **каталог с распакованным (нашим гибридным) IPSW** — не обязательно .ipsw;
- переопределения: `--override-kpf/--override-cpf/--override-pongo/--rsep/--sefw/--bbfw`.
Это ровно то, что у yigitzra1n делает `engine_restore -o --allow-unsupp hybrid_ipsw`.

**Загрузка (каждый раз, tethered):**
```
turdusra1n -t <iBoot.img4> -i <sep.img4> -p <sep.im4p> [-K <kpf>] [-e <bootargs>] [-V]
```
iBoot.img4/sep берутся из записанной прошивки. `-K` — наш KPF; `-e` — boot-args; `-V` verbose.

**Единственное, чего не хватает для попытки бута — гибридный каталог 16 для D111.** Всё
остальное (эксплойт, restore-движок, tethered-boot) готово и проверено.

### План сборки hybrid_ipsw (D111, из iPad7 16.6.1 + база 15.8.8)

1. Распаковать iPad7 16.6.1 IPSW в каталог (основа userspace/RootFS 16).
2. Заменить/добавить компоненты под D111:
   - **DeviceTree** → `halcyon dt merge` (d111ap база + рецепт) ✓;
   - **KernelCache** → ядро 16 (iPad7) + патчи (`halcyon kernel patch`) + релинк kext D111
     (`halcyon kernel extract` → релинкер): дисплей `ApplePinotLCD`, аудио `AppleCS42L71Audio`/
     `AppleCS35L26Amp`, питание/зарядка, Home — по карте EVT1;
   - **bootchain** (iBoot/iBSS/iBEC/LLB) под D111 — из 15.8.8 или 16, персонализация turdus сам;
   - **SEP/RestoreSEP** — d111 (SEP-less флаги на старте);
   - **ramdisk** + **trustcache** (`halcyon trustcache`) ✓;
   - **RootFS** — гибрид (userspace 16 + прошивки D111), APFS/Cryptex — `rootfs-assemble` (macOS, TODO).
3. `turdus_merula -o --allow-unsupport <каталог>` → запись.
4. `turdusra1n -t ...` → tethered-boot, лог в `halcyon boot-monitor`.

ВНИМАНИЕ: шаг 3 **пишет в NAND** (стирает устройство) — это реальный install, риск кирпича
(восстанавливается рестором 15.8.8). Делать только с собранным образом и свежим бэкапом.

## Поток prepare / install (A9, для ориентира)

- `prepare`: fetch 3 IPSW → `build_all.sh` → `02_patch_engine.py` (патчит turdus в `build/engine`)
  → `03_build_kernel_v6.py` (kernelcache) → `04_build_dtree_v5.py` (DeviceTree) →
  `05_build_ramdisk.py` (ramdisk + trustcache) → `06_build_rootfs.sh` (гибридный RootFS, sudo/APFS).
- `install`: STEP1 `--get-shcblock` (15.8.8); STEP2 `engine_restore -y -o --allow-unsupp --load-shcblock <block> hybrid_ipsw` (запись в NAND); STEP3 `boot`.
- `boot`: требует `hybrid_ipsw/098-...dmg` и `hw_init_probe.bin`, затем `pongo_wifi_boot.py` (шаг 3 выше).

## Карта портирования A9 (n71) → A10 (d111)

| Скрипт yigitzra1n (A9) | Что делает | Наш эквивалент для D111/A10 |
|---|---|---|
| движок `engine_*` (turdus) | checkm8, SHC, tethered boot | **turdus поддерживает A10** — берём как есть |
| `mod_5.bin` / `mod_9.bin` / `hw_init_probe.bin` | KPF / SEP+args / hw init | пого-модули turdus; hw_init под D111 (см. ниже) |
| `03_build_kernel_v6.py` | патч+релинк ядра n71 | Halcyon `kernel patch` (patchfinder) + `relink` под d111, ядро xnu-8796 из iPad7 16.6.1 |
| `04_build_dtree_v5.py` | DeviceTree n71ap | **Halcyon `dt merge`** — база d111ap + рецепт ✓ движок готов |
| `relink_cs42l71.py` / `relink_cs35l19.py` | релинк аудио-кодеков | релинк `AppleCS42L71Audio` / `AppleCS35L26Amp` (наш `kernel extract`) |
| `05_build_ramdisk.py` | ramdisk + trustcache | ramdisk-сборщик (macOS, TODO) + Halcyon `trustcache` ✓ |
| `06_build_rootfs.sh` | гибридный RootFS (APFS, sudo) | `rootfs-assemble` (macOS, TODO — самый большой кусок, Cryptex/SSV) |
| `patch_securityd/locationd/mobileactivationd.py` | userspace под SEP-less | аналогичные патчи для d111 |
| `hw_init_probe` (PongoOS) | инициализация железа + bootlogo | собрать под t8010/d111 |

## Что это значит

yigitzra1n — это **готовый рабочий порт для A9**. Для A10 нужно повторить его ~6 build-скриптов
под d111 + iPad7-16.6.1-донор; загрузочный уровень (turdus + пого-модули) A10 уже поддерживает.
Halcyon-инструменты — это и есть строительные блоки этих скриптов (compat, kernel diff/extract/
patch, dt merge, trustcache, panic/boot-monitor). Самые тяжёлые остатки: hw_init под D111,
релинк аудио, и rootfs-assemble (APFS/Cryptex на macOS).

Самый короткий первый шаг к живому 16 на D111: **tethered-boot движком turdus** (engine_boot +
SHC + пого-модули) с минимальным hybrid_ipsw, добиваясь, чтобы ядро 16 стартовало и печатало в
serial — дальше по логам (boot-monitor) чиним DeviceTree/патчи/релинк.
