# EVT1 — находки (iPhone 7 Plus d111ap)

Источник: `halcyon compat` базы **15.8.8 (19H422) d111ap** против донора SoC
**iPad 7 16.6.1 (20G81) j171ap**. Полная карта — `docs/COMPAT_MAP.md` (генерируется).

## Ядро
- XNU: `xnu-8020.241.44` (Darwin 21.6.0) → `xnu-8796.142.1` (Darwin 22.6.0), оба `RELEASE_ARM64_T8010`.
- Донорское ядро действительно под A10/T8010 → iPad 7 — корректный SoC-донор.
- KernelCache доноров: `kernelcache.release.ipad7c`.

## DeviceTree: нужен merge на базе D111, не замена
55 узлов только у iPhone, 32 только у iPad, 4 смены `compatible`. Конкретные задачи для `dt-merge`:

| Подсистема | iPhone (D111) | iPad (J171) | Вывод |
|---|---|---|---|
| Мультитач | `spi2/multi-touch` | `spi3/multi-touch` | взять iPhone-разводку (шина отличается) |
| Touch ID / Home (Mesa) | `spi3/mesa` | `spi2/mesa` | iPhone-разводка; завязано на SEP |
| Wi-Fi | `uart4/wlan`, `pci-bridge2/wlan` | `uart2/wlan`, `pci-bridge3/wlan` | переразвести на iPhone |
| Bluetooth | `uart1/bluetooth` | `uart3/bluetooth` | переразвести |
| GPS / NFC(stockholm) | `uart2/gps`, `uart3/stockholm` | `uart1/gps`, `uart4/stockholm` | переразвести |
| Дисплей | `mipi-dsim/lcd` | `displayport` + `lpdp-phy` | разный pipe — ключевой риск |
| Аудио | своя топология (mca/codec/speaker-top) | иная (audio-speaker ×N, mikeybus) | портировать iPhone-аудио |
| Taptic | `product/haptics` | — | только у iPhone, сохранить |
| Зарядка | `charger,n88` | `charger,k48` | смена compatible → свой charger |
| Baseband | `baseband`, `baseband-pcie`, `baseband-vol` | — | research-трек (сотовая) |
| Идентичность | `D111AP/iPhone9,4` | `J171AP/iPad7,11` | привести к D111AP |

## Структура образа 16: Cryptex1 (новое)
В 16 появились `Cryptex1,SystemOS` / `Cryptex1,AppOS` + их trust cache и root_hash, плюс SSV.
RootFS iOS 16 разбита на запечатанный системный том + Cryptex — иначе, чем в 15. Влияет на
`rootfs-assemble` (EVT2): собирать надо с учётом cryptex/SSV, а не как монолитный dmg 15.x.

## Компоненты
- **Сохранить из 15 (нет у донора):** `Homer`, `Liquid` (iPhone-специфика), baseband, iPhone-глифы батареи.
- **Новое в 16, требует внимания:** `Cryptex1,*`, `Multitouch` (прошивка тача iPad — нам не подходит,
  у D111 свой), `SE,UpdatePayload` (Stockholm5, Apple Pay NFC).
- **SEP:** `sep-firmware.d111` vs `sep-firmware.j171` — per-board, research-трек (`docs/SEP.md`).

## Что это меняет в плане
- `dt-merge` подтверждён и конкретизирован: база — DT D111 из 15, портировать 16-е изменения
  по таблице выше. Главные риски DT — **дисплей** (mipi-dsim vs displayport) и **аудио**.
- `rootfs-assemble` должен учитывать **Cryptex1/SSV** (новое наблюдение, уточнить на EVT2).
- Порядок приоритетов для первого загрузочного образа: идентичность + тач + дисплей + Wi-Fi,
  остальное (аудио, Taptic, зарядка) — после первого UI.

## Дальше по EVT1
Инвентаризация ядра: `halcyon kernel diff` (KernelCache 15 D111 ↔ KernelCache 16 iPad) —
какие драйверы D111 отсутствуют в ядре 16 (кандидаты на `kext-relink`). → `docs/KEXT_MAP.md`.
