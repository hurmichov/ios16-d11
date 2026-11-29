#!/usr/bin/env bash
#
# Halcyon — assemble a hybrid iOS 16 IPSW directory for D111 (macOS).  [SCAFFOLD]
#
# turdus_merula accepts a DIRECTORY of extracted IPSW files:
#     turdus_merula -o --allow-unsupport <this directory>
# This script stages that directory: it starts from the donor iPad7 16.x IPSW and
# swaps in the D111 components we can build (DeviceTree, kernelcache, trustcache),
# mounts the 16 system volume for inspection, and MARKS the hard parts (RootFS
# overlay + SSV re-seal + Cryptex + BuildManifest identity) as research TODO — those
# are device-driven and cannot be done blindly. It never writes to the phone and
# never deletes the source IPSWs.
#
# Usage:
#   scripts/build-rootfs.sh \
#       --donor ipsw/iPad_10.2_16.6.1_20G81_Restore.ipsw \
#       --base  ipsw/iPhone_5.5_P3_15.8.8_19H422_Restore.ipsw \
#       [--dt build/out/DeviceTree.d111ap.im4p] [--kc build/kernelcache.patched] \
#       [--tc build/trustcache.img4] [--out build/hybrid]
#
set -uo pipefail

DONOR="" ; BASE="" ; DT="" ; KC="" ; TC="" ; OUT="build/hybrid"
while [ $# -gt 0 ]; do
    case "$1" in
        --donor) DONOR="$2"; shift 2;; --base) BASE="$2"; shift 2;;
        --dt) DT="$2"; shift 2;; --kc) KC="$2"; shift 2;;
        --tc) TC="$2"; shift 2;; --out) OUT="$2"; shift 2;;
        *) echo "unknown arg: $1"; exit 2;;
    esac
done

say()  { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }
info() { printf '   %s\n' "$*"; }
todo() { printf '\033[33m   TODO %s\033[0m\n' "$*"; }
die()  { printf '\033[31m   x %s\033[0m\n' "$*"; exit 1; }

[ "$(uname)" = "Darwin" ] || die "RootFS assembly needs macOS (hdiutil/asr/apfs)."
[ -n "$DONOR" ] && [ -f "$DONOR" ] || die "need --donor <iPad7 16.x IPSW>"
[ -n "$BASE" ]  && [ -f "$BASE" ]  || die "need --base <iPhone 7+ 15.8.8 IPSW>"

say "1. Extract donor 16 IPSW -> $OUT"
mkdir -p "$OUT"
info "unzip $DONOR ..."
unzip -o "$DONOR" -d "$OUT" >/dev/null || die "unzip failed"
MANIFEST="$OUT/BuildManifest.plist"
[ -f "$MANIFEST" ] && info "BuildManifest present" || todo "no BuildManifest — check IPSW"

say "2. Locate the system OS image (iOS 16 is SSV + Cryptex)"
OSDMG="$(ls "$OUT"/*.dmg 2>/dev/null | while read -r f; do
    sz=$(stat -f%z "$f"); [ "$sz" -gt 500000000 ] && echo "$f"; done | head -1)"
if [ -n "${OSDMG:-}" ]; then
    info "OS dmg: $OSDMG"
    info "inspecting (read-only, no write):"
    hdiutil imageinfo "$OSDMG" 2>/dev/null | grep -Ei 'Format|Checksum|partition|APFS' | sed 's/^/     /' || true
    todo "iOS 16 uses a sealed System Volume (SSV) + Cryptex1 (SystemOS/AppOS)."
    todo "Mounting + modifying + re-sealing it is the core research step (see below)."
else
    todo "no large OS dmg found — the 16 OS may be split across Cryptex dmgs; inspect $OUT/Firmware"
fi

say "3. Swap in D111 components we have built"
if [ -n "$DT" ] && [ -f "$DT" ]; then
    DST="$OUT/Firmware/all_flash/DeviceTree.d111ap.im4p"
    mkdir -p "$(dirname "$DST")"; cp "$DT" "$DST"; info "DeviceTree -> $DST"
else todo "DeviceTree not supplied (--dt). Build it: halcyon dt merge ... --im4p"; fi
if [ -n "$KC" ] && [ -f "$KC" ]; then
    cp "$KC" "$OUT/kernelcache.release.d111"; info "kernelcache -> kernelcache.release.d111"
else todo "kernelcache not supplied (--kc). Build it: patch+relink the 16 kernel for D111"; fi
if [ -n "$TC" ] && [ -f "$TC" ]; then
    cp "$TC" "$OUT/Firmware/d111.trustcache"; info "trustcache -> Firmware/d111.trustcache"
else todo "trustcache not supplied (--tc). Build it: halcyon trustcache build --im4p"; fi

say "4. RootFS / identity — RESEARCH (device-driven, not automatable blindly)"
todo "BuildManifest: add/retarget a D111 (iPhone9,4 d111ap) build identity so turdus"
todo "  personalises for your device. The donor manifest only has iPad identities."
todo "RootFS overlay: hdiutil attach -readonly the 16 system volume, asr to a new"
todo "  read/write APFS image, overlay D111 firmware + SEP-less userspace patches"
todo "  (securityd/soft-AKS, locationd, skip-setup, sshd), then re-seal SSV / rebuild Cryptex."
todo "SEP: start SEP-less (DeviceTree flags + boot-arg sepfw-load-at-boot=0)."
todo "bootchain: iBoot/iBSS/iBEC/LLB for d11 — turdus personalises; ensure they're present."

say "5. Next"
info "When the directory is complete (and only then), with a fresh backup:"
info "   turdus_merula -o --allow-unsupport $OUT        # WRITES NAND — wipes device"
info "   turdusra1n -t <iBoot.img4> -i <sep.img4> -p <sep.im4p> -V -e '<bootargs>'"
info "   <pongo/kernel serial> | python3 -m halcyon boot-monitor -v"
info "This scaffold did the mechanical staging; the TODO items above are the real work,"
info "iterated against boot-monitor logs at EVT3."
