"""Kernel patch engine (EVT2 `kernel-patch`).

A deterministic search-and-patch engine over a Mach-O, driven by a recipe — the same
recipe-driven shape as dt-merge. Patterns use hex with `??` wildcards; searches can be
confined to a named segment (e.g. __TEXT_EXEC). Replacement length must equal the match
length. By default a pattern must match exactly once (ambiguous/zero matches are refused),
so a wrong patch can't be applied silently.

This is the ENGINE. The actual AMFI / code-signing / SEP-less patterns are build-specific
and must be verified on the real iOS 16 kernel at EVT3 — they live in a recipe, not here.
"""

from __future__ import annotations

import json
from pathlib import Path

from halcyon.modules import kernelcache as kc


class PatchError(ValueError):
    pass


def parse_pattern(spec: str) -> tuple[bytes, bytes]:
    """'aa bb ?? cc' -> (pattern_bytes, mask) where mask byte 1=must-match, 0=wildcard."""
    pat, mask = bytearray(), bytearray()
    for tok in spec.split():
        if tok in ("??", "?", "xx"):
            pat.append(0)
            mask.append(0)
        else:
            pat.append(int(tok, 16))
            mask.append(1)
    if not pat:
        raise PatchError("empty pattern")
    return bytes(pat), bytes(mask)


def _match_at(data: bytes, i: int, pat: bytes, mask: bytes) -> bool:
    for j in range(len(pat)):
        if mask[j] and data[i + j] != pat[j]:
            return False
    return True


def find_all(data: bytes, pat: bytes, mask: bytes, start: int = 0, end: int | None = None) -> list[int]:
    end = len(data) if end is None else min(end, len(data))
    out, n = [], len(pat)
    i = start
    while i <= end - n:
        if _match_at(data, i, pat, mask):
            out.append(i)
        i += 1
    return out


def _segment_range(macho: bytes, segname: str) -> tuple[int, int]:
    for s in kc.segments(macho):
        if s["name"] == segname:
            return s["fileoff"], s["fileoff"] + s["filesize"]
    raise PatchError(f"segment not found: {segname}")


def find(macho: bytes, spec: str, segment: str | None = None) -> list[dict]:
    pat, mask = parse_pattern(spec)
    start, end = (0, None)
    seg = None
    if segment:
        start, end = _segment_range(macho, segment)
        seg = next(s for s in kc.segments(macho) if s["name"] == segment)
    hits = find_all(macho, pat, mask, start, end)
    out = []
    for off in hits:
        vmaddr = seg["vmaddr"] + (off - seg["fileoff"]) if seg else None
        out.append({"fileoff": off, "vmaddr": vmaddr})
    return out


def load_recipe(path: str | Path) -> list[dict]:
    p = Path(path)
    if p.suffix == ".json":
        data = json.loads(p.read_text())
    else:
        import tomllib
        data = tomllib.loads(p.read_text())
    ops = data.get("patch", data) if isinstance(data, dict) else data
    if not isinstance(ops, list):
        raise PatchError("recipe must be a list of patches (or a table with [[patch]])")
    return ops


def apply(macho: bytes, recipe: list[dict]) -> tuple[bytes, list[str]]:
    buf = bytearray(macho)
    log = []
    for i, p in enumerate(recipe):
        if not isinstance(p, dict) or "find" not in p:
            continue  # allow a leading _comment entry
        pat, mask = parse_pattern(p["find"])
        repl, _rm = parse_pattern(p["replace"])
        if len(repl) != len(pat):
            raise PatchError(f"[{i}] replace length {len(repl)} != find length {len(pat)}")
        seg = p.get("segment")
        start, end = _segment_range(bytes(buf), seg) if seg else (0, len(buf))
        hits = find_all(bytes(buf), pat, mask, start, end)
        if "nth" in p:
            if p["nth"] >= len(hits):
                raise PatchError(f"[{i}] {p.get('name','?')}: nth={p['nth']} but {len(hits)} match(es)")
            targets = [hits[p["nth"]]]
        else:
            if len(hits) != 1:
                raise PatchError(f"[{i}] {p.get('name','?')}: pattern matched {len(hits)} times "
                                 f"(need exactly 1, or set 'nth')")
            targets = hits
        for off in targets:
            for j in range(len(repl)):
                if mask[j]:  # keep wildcard bytes unchanged
                    buf[off + j] = repl[j]
        log.append(f"{p.get('name', 'patch')} @ {hex(targets[0])}")
    return bytes(buf), log
