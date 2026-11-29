"""Trust cache builder (EVT2 `trustcache`).

A static trust cache lets AMFI accept our ad-hoc-signed binaries (kexts, daemons).
Format (v1, little-endian header):

    uint32 version (1)
    uint8  uuid[16]
    uint32 num_entries
    entry[num_entries]: uint8 cdhash[20]; uint8 hash_type; uint8 flags   (sorted by cdhash)

`cdhash(macho)` computes the SHA-256 CDHash from an embedded code signature
(LC_CODE_SIGNATURE -> CS_SuperBlob -> CodeDirectory), truncated to 20 bytes.
"""

from __future__ import annotations

import hashlib
import struct
import uuid as _uuid

LC_CODE_SIGNATURE = 0x1D
CSMAGIC_EMBEDDED_SIGNATURE = 0xFADE0CC0
CSMAGIC_CODEDIRECTORY = 0xFADE0C02
CS_HASHTYPE_SHA256 = 2
MH_MAGIC_64 = 0xFEEDFACF


class TrustCacheError(ValueError):
    pass


def _code_directories(macho: bytes) -> list[bytes]:
    """Return every CodeDirectory blob in the Mach-O's embedded signature."""
    ncmds = struct.unpack_from("<I", macho, 16)[0]
    off = 32
    cs = None
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", macho, off)
        if cmd == LC_CODE_SIGNATURE:
            dataoff, datasize = struct.unpack_from("<II", macho, off + 8)
            cs = macho[dataoff:dataoff + datasize]
            break
        off += cmdsize
    if not cs or struct.unpack_from(">I", cs, 0)[0] != CSMAGIC_EMBEDDED_SIGNATURE:
        return []
    count = struct.unpack_from(">I", cs, 8)[0]
    out = []
    for i in range(count):
        _btype, boff = struct.unpack_from(">II", cs, 12 + i * 8)
        if boff + 8 <= len(cs) and struct.unpack_from(">I", cs, boff)[0] == CSMAGIC_CODEDIRECTORY:
            blen = struct.unpack_from(">I", cs, boff + 4)[0]
            out.append(cs[boff:boff + blen])
    return out


def cdhash(macho: bytes) -> bytes:
    """SHA-256 CDHash (20 bytes) of the Mach-O's code directory."""
    cds = _code_directories(macho)
    if not cds:
        raise TrustCacheError("no CodeDirectory (unsigned Mach-O?)")
    # prefer a SHA-256 code directory; fall back to the last one
    best = cds[-1]
    for cd in cds:
        if len(cd) > 37 and cd[37] == CS_HASHTYPE_SHA256:
            best = cd
            break
    return hashlib.sha256(best).digest()[:20]


def build(cdhashes: list[bytes], uuid: bytes | None = None,
          hash_type: int = CS_HASHTYPE_SHA256) -> bytes:
    seen = sorted({h for h in cdhashes})
    for h in seen:
        if len(h) != 20:
            raise TrustCacheError(f"cdhash must be 20 bytes, got {len(h)}")
    u = uuid if uuid is not None else _uuid.uuid4().bytes
    if len(u) != 16:
        raise TrustCacheError("uuid must be 16 bytes")
    out = struct.pack("<I", 1) + u + struct.pack("<I", len(seen))
    for h in seen:
        out += h + struct.pack("<BB", hash_type, 0)
    return out


def parse(blob: bytes) -> dict:
    version = struct.unpack_from("<I", blob, 0)[0]
    u = blob[4:20]
    n = struct.unpack_from("<I", blob, 20)[0]
    entries = []
    for i in range(n):
        base = 24 + i * 22
        entries.append(blob[base:base + 20].hex())
    return {"version": version, "uuid": _uuid.UUID(bytes=u) if len(u) == 16 else None,
            "entries": entries}
