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

say "2. pongoOS"
clone https://github.com/checkra1n/pongoOS pongoOS
if ( cd pongoOS && make >/tmp/pongo-build.log 2>&1 ) && ls "$DEST"/pongoOS/build/Pongo*.bin >/dev/null 2>&1; then
    ok "built: $(ls "$DEST"/pongoOS/build/Pongo*.bin | head -1)"
else
    warn "pongoOS build failed — see /tmp/pongo-build.log and pongoOS/README.md"
    warn "(needs Xcode CLT clang; some versions need 'make -C pongoOS' from a clean env)"
fi

say "3. Achilles (easiest checkm8 + Boot PongoOS on A10)"
clone https://github.com/alfiecg24/Achilles Achilles
if ( cd Achilles && make >/tmp/achilles-build.log 2>&1 ) && [ -x "$DEST/Achilles/Achilles" ]; then
    ok "built: $DEST/Achilles/Achilles"
else
    warn "Achilles didn't build via make — it may be an Xcode project."
    warn "Open $DEST/Achilles in Xcode and Build, or see its README. (/tmp/achilles-build.log)"
fi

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
