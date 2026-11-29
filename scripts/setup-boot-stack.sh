#!/usr/bin/env bash
#
# Halcyon — best-effort installer for the EXTERNAL checkm8/pongoOS boot stack (macOS).
#
# Clones and tries to build the tools boot.sh needs. It is BEST-EFFORT: build steps
# for these projects change, so for anything that fails it points you at that repo's
# README instead of pretending. Nothing here touches the phone.
#
# Usage:   scripts/setup-boot-stack.sh [dest-dir]    (default: ~/halcyon/stack)
#
set -uo pipefail

DEST="${1:-$HOME/halcyon/stack}"
mkdir -p "$DEST"; cd "$DEST" || exit 1

ok()   { printf '\033[32m   ✓ %s\033[0m\n' "$*"; }
warn() { printf '\033[33m   ! %s\033[0m\n' "$*"; }
say()  { printf '\n\033[1m== %s ==\033[0m\n' "$*"; }

say "0. Prerequisites"
command -v brew >/dev/null 2>&1 || { warn "Homebrew not found — install from https://brew.sh"; exit 1; }
command -v xcode-select >/dev/null 2>&1 && xcode-select -p >/dev/null 2>&1 || warn "run: xcode-select --install"
brew install libusb make >/dev/null 2>&1 && ok "libusb, make" || warn "brew install libusb make failed — check brew"

clone() {  # clone $1 into $2 (recursive), skip if present
    local url="$1" dir="$2"
    if [ -d "$dir/.git" ]; then ok "$dir already cloned"; else
        git clone --recursive "$url" "$dir" >/dev/null 2>&1 && ok "cloned $dir" || warn "clone failed: $url"
    fi
}

RESULT=""

say "1. gaster (checkm8)"
clone https://github.com/0x7ff/gaster gaster
if ( cd gaster && make >/tmp/gaster-build.log 2>&1 ) && [ -x "$DEST/gaster/gaster" ]; then
    ok "built: $DEST/gaster/gaster"
    RESULT+="GASTER=$DEST/gaster/gaster "
else
    warn "gaster build failed — see /tmp/gaster-build.log and gaster/README"
fi

say "2. Achilles (all-in-one: checkm8 + boot pongoOS + pongoterm, A10 tested)"
clone https://github.com/alfiecg24/Achilles Achilles
if ( cd Achilles && make >/tmp/achilles-build.log 2>&1 ) && [ -x "$DEST/Achilles/build/Achilles" ]; then
    ok "built: $DEST/Achilles/build/Achilles"
    RESULT+="ACHILLES=$DEST/Achilles/build/Achilles "
else
    warn "Achilles build failed — see /tmp/achilles-build.log and Achilles/README.md"
    warn "needs: brew install libimobiledevice libusb openssl  (crypto/usb/imobiledevice)"
fi

say "3. pongoOS (OPTIONAL — Achilles already bundles pongoOS + pongoterm)"
info "Skipping a standalone pongoOS build: Achilles supersedes it, and pongoOS 2.5.x"
info "does not build on the newest macOS clang (strict -Werror) without full Xcode + iOS SDK."
info "Build it only if you specifically need a standalone Pongo.bin (then: full Xcode + relax -Werror)."

say "Summary"
printf '   Built binaries are under: %s\n' "$DEST"
if [ -n "$RESULT" ]; then
    printf '   For scripts/boot.sh you can use:\n     %s\n' "$RESULT"
fi
cat <<'EOF'

   Still external / not auto-buildable here:
   - pongoterm (talk to the Pongo shell over USB): comes with the pongoOS/checkra1n
     ecosystem; build it from the same source tree or get it from checkra1n releases.
   - A loader that sends a CUSTOM iOS 16 kernelcache+DeviceTree+ramdisk and boots it
     (turdus_m3rula-style). This is the hard, separate piece — obtain it yourself.

   Next: once a checkm8 tool and a Pongo loader are built, run e.g.
     GASTER=<path> PONGO_LOADER='<loader> --kc {kc} --dt {dt} --rd {rd}' scripts/boot.sh
EOF
