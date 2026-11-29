#!/usr/bin/env bash
#
# Halcyon — EVT3 first-boot helper for iPhone 7 Plus (D111, A10).
#
# WHAT THIS IS
#   A guided, RAM-boot attempt: checkm8 -> pongoOS -> load a (patched) iOS 16
#   kernelcache + DeviceTree + ramdisk, capture the console, classify it with
#   `halcyon boot-monitor`. It NEVER flashes anything — power-cycle returns the
#   phone to its stock OS. First expected result: the kernel prints its Darwin
#   version and panics at the root device. That already counts as "first boot".
#
# WHAT IT IS NOT
#   It does NOT contain checkm8 or pongoOS. Those are external tools you install
#   yourself (Halcyon only calls them). The script checks for them and, if they
#   are missing, prints exactly what to get and stops — it never fakes a boot.
#
# USAGE
#   cd <halcyon dir>; source .venv/bin/activate
#   scripts/boot.sh                 # walks every step with hints
#   GASTER=/path/to/gaster PONGO_LOADER="/path/to/loader {kc} {dt} {rd}" scripts/boot.sh
#
set -uo pipefail

# ---- config (override via env) ---------------------------------------------
IPSW_DIR="${IPSW_DIR:-$HOME/halcyon/ipsw}"
WORK="${WORK:-/tmp/halcyon-boot}"
HALCYON="${HALCYON:-python3 -m halcyon}"
BASE_IPSW="${BASE_IPSW:-$(ls "$IPSW_DIR"/*15.8*.ipsw 2>/dev/null | head -1)}"
DONOR_IPSW="${DONOR_IPSW:-$(ls "$IPSW_DIR"/iPad*16*.ipsw 2>/dev/null | head -1)}"
DT_RECIPE="${DT_RECIPE:-profiles/dt-d111-ios16.json}"
# External stack (you set these once you have them):
GASTER="${GASTER:-}"             # checkm8 tool, e.g. /usr/local/bin/gaster
PONGO_LOADER="${PONGO_LOADER:-}" # command template with {kc} {dt} {rd} placeholders
BOOTARGS="${BOOTARGS:--v debug=0x8 serial=3 sepfw-load-at-boot=0 rd=md0}"
RAMDISK="${RAMDISK:-}"           # path to a ramdisk image, if you have one

say()  { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }
info() { printf '   %s\n' "$*"; }
warn() { printf '\033[33m   ! %s\033[0m\n' "$*"; }
die()  { printf '\033[31m   x %s\033[0m\n' "$*"; exit 1; }
have() { command -v "${1%% *}" >/dev/null 2>&1; }

# ---- 0. environment --------------------------------------------------------
say "0. Environment"
$HALCYON --version >/dev/null 2>&1 || die "halcyon not runnable. Did you 'source .venv/bin/activate'?"
python3 -c 'import pyimg4' 2>/dev/null && info "pyimg4: ok" || die "pyimg4 missing: pip install pyimg4 (in the venv)"
mkdir -p "$WORK"
[ -n "$BASE_IPSW" ]  && info "base IPSW : $BASE_IPSW"   || warn "no 15.8.x IPSW in $IPSW_DIR (needed for DeviceTree + restore fallback)"
[ -n "$DONOR_IPSW" ] && info "donor IPSW: $DONOR_IPSW"  || warn "no iPad 16.x IPSW in $IPSW_DIR (needed for the iOS 16 kernelcache)"

# ---- 1. assemble inputs (the parts Halcyon owns) ---------------------------
say "1. Assemble boot inputs"
if [ -n "$DONOR_IPSW" ]; then
    info "extracting iOS 16 kernelcache from donor ..."
    unzip -o "$DONOR_IPSW" 'kernelcache.release.*' -d "$WORK" >/dev/null 2>&1 || warn "kernelcache not found in donor IPSW"
    KC="$(ls "$WORK"/kernelcache.release.* 2>/dev/null | head -1)"
    [ -n "${KC:-}" ] && info "kernelcache: $KC  (patch later: halcyon kernel patch ... --recipe profiles/kernel-patch-d111.json)"
fi
if [ -n "$BASE_IPSW" ]; then
    info "extracting + merging DeviceTree (base D111 + recipe) ..."
    unzip -o "$BASE_IPSW" 'Firmware/all_flash/DeviceTree.d111ap.im4p' -d "$WORK" >/dev/null 2>&1 \
        && $HALCYON dt merge --base "$WORK/Firmware/all_flash/DeviceTree.d111ap.im4p" \
                    --recipe "$DT_RECIPE" --im4p -o "$WORK/DeviceTree.d111ap.im4p" \
        && DT="$WORK/DeviceTree.d111ap.im4p" && info "DeviceTree: $DT" \
        || warn "DeviceTree merge skipped (check the recipe paths)"
fi
[ -n "${RAMDISK:-}" ] && info "ramdisk: $RAMDISK" || warn "no ramdisk set (RAMDISK=...). Without one the kernel will stop at the root device — that is still a valid first boot."

# ---- 2. device in DFU ------------------------------------------------------
say "2. Put the phone in DFU"
info "Hold Vol-Down + Side ~8s, release Side, keep holding Vol-Down ~5s. Screen stays black."
info "Use a USB-A -> Lightning cable; USB-C -> Lightning often fails to enter DFU."
printf '   press Enter once the phone should be in DFU... '; read -r _ || true
$HALCYON device || warn "halcyon device did not confirm DFU (on a Hackintosh this is usually USB mapping)."

# ---- 3. external stack check ----------------------------------------------
say "3. checkm8 + pongoOS (external)"
MISSING=0
if [ -z "$GASTER" ] || ! have "$GASTER"; then
    warn "checkm8 tool not set. Install gaster (https://github.com/0x7ff/gaster) or ipwndfu,"
    warn "then re-run with:  GASTER=/path/to/gaster scripts/boot.sh"
    MISSING=1
else
    info "checkm8 tool: $GASTER"
fi
if [ -z "$PONGO_LOADER" ]; then
    warn "pongoOS loader not set. Build pongoOS (checkra1n/pongoOS) + a loader that sends"
    warn "kernelcache+DeviceTree+ramdisk, then set a command template, e.g.:"
    warn "  PONGO_LOADER='pongoterm --kc {kc} --dt {dt} --rd {rd}' scripts/boot.sh"
    MISSING=1
else
    info "pongo loader: $PONGO_LOADER"
fi
if [ "$MISSING" = 1 ]; then
    say "Stop: external boot stack not ready"
    info "Everything Halcyon owns is prepared in $WORK. Install the two tools above and re-run;"
    info "this script never flashes, so nothing on the phone changed."
    exit 2
fi

# ---- 4. boot + capture -----------------------------------------------------
say "4. checkm8 -> pongoOS -> boot (RAM, nothing flashed)"
"$GASTER" pwn || die "checkm8 (gaster pwn) failed. Re-enter DFU and retry."
info "booting pongoOS + image; boot-args: $BOOTARGS"
CMD="${PONGO_LOADER//\{kc\}/${KC:-MISSING_KC}}"
CMD="${CMD//\{dt\}/${DT:-MISSING_DT}}"
CMD="${CMD//\{rd\}/${RAMDISK:-}}"
LOG="$WORK/boot-$(date +%H%M%S).log"
info "capturing console -> $LOG  (classifying live)"
# Pipe the loader/console output through boot-monitor and tee a raw log.
eval "$CMD" 2>&1 | tee "$LOG" | $HALCYON boot-monitor -v || true

say "Done"
info "raw log : $LOG"
info "re-classify later:   $HALCYON boot-monitor --file $LOG -v"
info "panic on disk later: $HALCYON panic <panic-full.ips>"
info "recovery (if ever needed): power-cycle the phone; to restore stock, see docs/SAFETY.md"
