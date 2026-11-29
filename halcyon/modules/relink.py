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
        import struct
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
