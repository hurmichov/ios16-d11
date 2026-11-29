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
# IPSWs: prefer ./ipsw (project dir), then ~/halcyon/ipsw. Override with IPSW_DIR=...
if [ -z "${IPSW_DIR:-}" ]; then
    if [ -d "ipsw" ]; then IPSW_DIR="ipsw"; else IPSW_DIR="$HOME/halcyon/ipsw"; fi
fi
WORK="${WORK:-/tmp/halcyon-boot}"
HALCYON="${HALCYON:-python3 -m halcyon}"
BASE_IPSW="${BASE_IPSW:-$(ls "$IPSW_DIR"/*15.8*.ipsw 2>/dev/null | head -1)}"
DONOR_IPSW="${DONOR_IPSW:-$(ls "$IPSW_DIR"/iPad*16*.ipsw 2>/dev/null | head -1)}"
DT_RECIPE="${DT_RECIPE:-profiles/dt-d111-ios16.json}"
# External stack (you set these once you have them):
ACHILLES="${ACHILLES:-}"         # all-in-one checkm8 + pongoOS, e.g. ~/halcyon/stack/Achilles/build/Achilles
GASTER="${GASTER:-}"             # checkm8 tool, if not using Achilles
PONGO_LOADER="${PONGO_LOADER:-}" # Milestone B: command template with {kc} {dt} {rd} to boot a custom image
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

# ---- 3. choose the external boot path --------------------------------------
say "3. checkm8 + pongoOS (external)"
LOG="$WORK/boot-$(date +%H%M%S).log"

if [ -n "$ACHILLES" ] && have "$ACHILLES"; then
    # Milestone A: bring up pongoOS on the device with Achilles (does checkm8 itself).
    info "using Achilles: $ACHILLES"
    say "4A. Milestone A — boot pongoOS on the device (RAM, nothing flashed)"
    info "This proves checkm8 + pongoOS work on your D11. It does NOT yet boot our custom"
    info "iOS 16 image — that is Milestone B (needs a pongo-shell loader, below)."
    info "capturing -> $LOG"
    "$ACHILLES" -p -S -V -b "$BOOTARGS" 2>&1 | tee "$LOG" | $HALCYON boot-monitor -v || true
    say "Milestone A done"
    info "raw log: $LOG   (re-run: $HALCYON boot-monitor --file $LOG -v)"
    info "interactive pongo shell to explore commands:  $ACHILLES -T"
    MA_OK=1
else
    warn "Achilles not set. Easiest path: scripts/setup-boot-stack.sh, then"
    warn "  ACHILLES=~/halcyon/stack/Achilles/build/Achilles scripts/boot.sh"
    [ -n "$GASTER" ] && have "$GASTER" && info "(gaster present at $GASTER — checkm8 only; still need a pongo image/loader)"
    MA_OK=0
fi

# ---- 4B. Milestone B: boot our CUSTOM iOS 16 image -------------------------
say "4B. Milestone B — boot the custom iOS 16 image (loader required)"
if [ -z "$PONGO_LOADER" ]; then
    warn "No custom-image loader set (PONGO_LOADER). Achilles boots the device's own OS, not a"
    warn "foreign iOS 16 kernelcache. To RAM-boot OUR image you need a pongo-shell loader that"
    warn "sends kernelcache + DeviceTree + ramdisk and boots XNU (turdus_m3rula-style)."
    warn "Inputs are ready in $WORK. Set e.g.:"
    warn "  PONGO_LOADER='<loader> --kc {kc} --dt {dt} --rd {rd}' scripts/boot.sh"
    [ "$MA_OK" = 1 ] && info "Milestone A already gave you a real pongoOS log above." || true
    exit 2
fi
info "custom loader: $PONGO_LOADER"
CMD="${PONGO_LOADER//\{kc\}/${KC:-MISSING_KC}}"
CMD="${CMD//\{dt\}/${DT:-MISSING_DT}}"
CMD="${CMD//\{rd\}/${RAMDISK:-}}"
LOGB="$WORK/boot16-$(date +%H%M%S).log"
info "booting custom image; boot-args: $BOOTARGS ; capturing -> $LOGB"
eval "$CMD" 2>&1 | tee "$LOGB" | $HALCYON boot-monitor -v || true

say "Done"
info "raw log : $LOGB"
info "re-classify:   $HALCYON boot-monitor --file $LOGB -v"
info "panic on disk: $HALCYON panic <panic-full.ips>"
info "recovery: power-cycle the phone; to restore stock, see docs/SAFETY.md"
