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
- `dt-merge`: **база D111 из 15 уже содержит правильную iPhone-разводку** (тач на spi2, Wi-Fi на
  uart4, дисплей mipi-dsim и т.д.) — поэтому её НЕ надо переразводить под iPad. Рецепт получается
  **точечным**: идентичность (D111AP), удаление baseband-узлов (на старте без сотовой), и
  SEP-less/16-специфичные флаги — последние выясняются эмпирически на EVT3. Таблица различий выше —
  это то, что отличает iPhone от iPad (почему нельзя брать DT айпада), а не список правок базы.
  Главные риски — совместимость DT D111(15) с ядром 16 по **дисплею** и **аудио**, проверяется загрузкой.
- `rootfs-assemble` должен учитывать **Cryptex1/SSV** (новое наблюдение, уточнить на EVT2).
- Порядок приоритетов для первого загрузочного образа: идентичность + тач + дисплей + Wi-Fi,
  остальное (аудио, Taptic, зарядка) — после первого UI.

## Карта kext (kernel diff: D111 15 ↔ iPad7 16)
Ядра A10 — MH_EXECUTE prelink, kext в `__PRELINK_INFO` (bare `<dict>` + CF ID/IDREF).
«Only in A» = драйверы D111, отсутствующие в ядре 16 → кандидаты на `kext-relink`:

| Группа | Kext | Трек |
|---|---|---|
| Дисплей | `ApplePinotLCD` (MIPI-DSI панель) | перенос, приоритет (картинка) |
| Аудио | `AppleCS42L71Audio`, `AppleCS35L26Amp`, `AppleMaggieARCAudio`, `AppleVirtualMCA`, `IOBorealisOwl` | перенос (как yigitzra1n) |
| Питание | `AppleD2333PMU`, `AppleChestnutDisplayPMU`, `AppleAD81006` | перенос |
| Зарядка | `AppleSN2400Charger`, `AppleC26Charger` | перенос |
| Home/HID | `AppleHomerDriver`, `AppleProxDriver`, `AppleHIDTransportUART` | перенос |
| Baseband | `AppleBasebandN71`, `AppleBasebandPCIMAVControl`, `AppleBasebandPCIMAVPDP` | research (сотовая), отложить |
| Не железо | `LSKDIOKit` (FairPlay), `ProvInfoIOKit` | на первый бут не нужны |

**Уже есть в ядре 16 (переносить НЕ надо, только правка DeviceTree):** мультитач
(`AppleMultitouchSPI`), GPU (AGX), Wi-Fi (BCM), Bluetooth — их нет в «Only in A».

Набор узкий и преимущественно листовой — тот же класс, что успешно релинкал yigitzra1n на A9,
то есть подход для A10 правдоподобен.

### Про категорию B/C: статически не определяется
Проверено на реальных ядрах: `kernel symbols` → ядро определяет 5735 (15) / 5872 (16) символов,
но вырезанные kext имеют `LC_SYMTAB` с **`nsyms 0`** — ссылки на ядро уже pre-bound при прелинке.
Таблицы импортов у kext нет, поэтому `kernel resolve` для всех выдаёт `?`, и предсказать
B/C по символам из этих файлов нельзя (свойство формата prelink RELEASE, не баг).
Категория определяется **эмпирически на EVT3** по логам загрузки (как и у yigitzra1n).
Возможный, но трудоёмкий статический путь на будущее — обратное отображение указателей-фиксапов
kext на адреса ядра 15 → имена → проверка в ядре 16 (не приоритет).

## Статус EVT1 — закрыт
Есть карта компонентов (`COMPAT_MAP.md`), карта DeviceTree (выше) и карта kext (выше).
Дальше — EVT2 (`docs/EVT2_PLAN.md`), приоритет первого образа: идентичность + тач + дисплей + Wi-Fi.
