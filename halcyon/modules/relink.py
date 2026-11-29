"""kext-relink groundwork (EVT2).

The relinker's first primitive: carve a named kext's Mach-O out of a prelink
kernelcache (the A10 iOS 15/16 format, MH_EXECUTE), using the kext's
`_PrelinkExecutableLoadAddr`/`_PrelinkExecutableSize` from __PRELINK_INFO and the
kernelcache's segment map (vmaddr -> file offset).

This does NOT yet relink (relocate + resolve symbols against the donor kernel +
rewrite fixups). It extracts, so individual drivers can be inspected and diffed,
and reports symbol-table availability, which decides whether per-symbol relink
analysis is even possible on stripped RELEASE kernelcaches.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from halcyon.modules import kernelcache as kc


@dataclass
class KextImage:
    bundle_id: str
    load_addr: int
    size: int
    data: bytes

    @property
    def is_macho(self) -> bool:
        return self.data[:4] == struct.pack("<I", kc.MH_MAGIC_64)


def _prelink_entries(macho: bytes) -> list[dict]:
    prelink, _ = kc._parse_prelink_info(macho)  # noqa: SLF001 (shared module)
    # _parse_prelink_info gives Kext objects; re-read raw dicts for the addr/size fields
    info = None
    for cmd, off, _sz in kc.iter_load_commands(macho):
        if cmd == kc.LC_SEGMENT_64 and kc._cstr(macho[off + 8:off + 24]) == "__PRELINK_INFO":
            nsects = __import__("struct").unpack_from("<I", macho, off + 64)[0]
            so = off + 72
            for _s in range(nsects):
                if kc._cstr(macho[so:so + 16]) == "__info":
                    import struct
                    _a, size, foff = struct.unpack_from("<QQI", macho, so + 32)
                    info = kc._load_prelink_plist(macho[foff:foff + size].rstrip(b"\0"))
                so += 80
    if not isinstance(info, dict):
        return []
    entries = info.get("_PrelinkInfoDictionary", [])
    return [e for e in entries if isinstance(e, dict)]


def extract_kext(macho: bytes, bundle_id: str) -> KextImage | None:
    macho = kc.to_macho(macho)
    segs = kc.segments(macho)
    for e in _prelink_entries(macho):
        if e.get("CFBundleIdentifier") != bundle_id:
            continue
        load = e.get("_PrelinkExecutableLoadAddr")
        size = e.get("_PrelinkExecutableSize")
        if load is None:
            return KextImage(bundle_id, 0, 0, b"")
        foff = kc.vm_to_file(segs, load)
        if foff is None:
            return KextImage(bundle_id, load, size or 0, b"")
        data = macho[foff:foff + size] if size else macho[foff:foff + 0x200000]
        return KextImage(bundle_id, load, size or len(data), data)
    return None


def symbol_report(path_or_macho: bytes) -> dict:
    """Top-level kernelcache symbol availability (are RELEASE symbols present?)."""
    macho = kc.to_macho(path_or_macho)
    return kc.symtab_counts(macho)


def _read_symtab(buf: bytes, lc_off: int, want_undef: bool) -> set[str]:
    symoff, nsyms, stroff, strsize = struct.unpack_from("<IIII", buf, lc_off + 8)
    names: set[str] = set()
    want = 0x0 if want_undef else 0xe
    for i in range(nsyms):
        b = symoff + i * 16
        if b + 16 > len(buf):
            break
        n_strx = struct.unpack_from("<I", buf, b)[0]
        n_type = buf[b + 4]
        if n_type & 0xe0 or not n_strx:  # N_STAB or no name
            continue
        if (n_type & 0x0e) == want:
            end = buf.find(b"\0", stroff + n_strx)
            if end > 0:
                names.add(buf[stroff + n_strx:end].decode("ascii", "replace"))
    return names


def kernel_defined_symbols(kc_macho: bytes) -> set[str]:
    """Names the kernel defines (what kexts can link against)."""
    for cmd, off, _sz in kc.iter_load_commands(kc_macho):
        if cmd == kc.LC_SYMTAB:
            return _read_symtab(kc_macho, off, want_undef=False)
    return set()


def kext_imports(kc_macho: bytes, load_addr: int) -> set[str]:
    """Undefined symbols a prelinked kext references (its kernel imports).
    The kext's LC_SYMTAB offsets point into the shared kernelcache __LINKEDIT."""
    segs = kc.segments(kc_macho)
    foff = kc.vm_to_file(segs, load_addr)
    if foff is None or kc_macho[foff:foff + 4] != struct.pack("<I", kc.MH_MAGIC_64):
        return set()
    ncmds = struct.unpack_from("<I", kc_macho, foff + 16)[0]
    off = foff + 32
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", kc_macho, off)
        if cmdsize < 8:
            break
        if cmd == kc.LC_SYMTAB:
            return _read_symtab(kc_macho, off, want_undef=True)
        off += cmdsize
    return set()


@dataclass
class ResolveResult:
    bundle_id: str
    imports: int
    missing: list[str]

    @property
    def category(self) -> str:
        if self.imports == 0:
            return "?"          # no import symtab (pre-bound/stripped)
        return "B" if not self.missing else "C"


def resolve(kc15: bytes, kc16: bytes, bundle_ids: list[str]) -> list[ResolveResult]:
    kc15 = kc.to_macho(kc15)
    kc16 = kc.to_macho(kc16)
    defined16 = kernel_defined_symbols(kc16)
    entries = {e.get("CFBundleIdentifier"): e for e in _prelink_entries(kc15)}
    out = []
    for bid in bundle_ids:
        e = entries.get(bid)
        if not e or e.get("_PrelinkExecutableLoadAddr") is None:
            out.append(ResolveResult(bid, 0, []))
            continue
        imps = kext_imports(kc15, e["_PrelinkExecutableLoadAddr"])
        missing = sorted(imps - defined16)
        out.append(ResolveResult(bid, len(imps), missing))
    return out
