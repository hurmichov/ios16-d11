"""DeviceTree merge engine (EVT2 `dt-merge`).

Builds the D111 DeviceTree for iOS 16 by taking the D111 (iOS 15) tree as the base
and applying an ordered recipe of operations — the concrete changes are the ones
catalogued in docs/EVT1_FINDINGS.md (identity, bus rewiring, charger, etc.).

A recipe is a list of operations (JSON or TOML):
  {"action": "set-compatible", "path": "",        "value": ["D111AP","iPhone9,4","AppleARM"]}
  {"action": "set-prop",       "path": "charger", "name": "compatible", "value_str": "charger,n88"}
  {"action": "set-prop",       "path": "x",       "name": "p", "value_hex": "01000000"}
  {"action": "delete-node",    "path": "baseband"}
  {"action": "copy-node",      "donor_path": "arm-io/aop/iop-aop-nub/aop-audio", "to_parent": "arm-io/aop/iop-aop-nub"}

Paths are '/'-separated child names under the root ('' = root).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from halcyon.modules import devicetree as dt


class RecipeError(ValueError):
    pass


def load_recipe(path: str | Path) -> list[dict]:
    p = Path(path)
    text = p.read_text()
    if p.suffix == ".json":
        data = json.loads(text)
    else:
        import tomllib
        data = tomllib.loads(text)
    ops = data.get("op", data) if isinstance(data, dict) else data
    if not isinstance(ops, list):
        raise RecipeError("recipe must be a list of operations (or a table with [[op]])")
    return ops


def _prop_value(op: dict) -> bytes:
    if "value_hex" in op:
        return bytes.fromhex(op["value_hex"])
    if "value_str" in op:
        return op["value_str"].encode() + b"\0"
    if "value_bytes" in op:
        return bytes(op["value_bytes"])
    raise RecipeError(f"set-prop needs value_str/value_hex/value_bytes: {op}")


def apply(base: dt.DTNode, donor: dt.DTNode | None, ops: list[dict]) -> list[str]:
    log = []
    for i, op in enumerate(ops):
        if not isinstance(op, dict) or "action" not in op:
            continue  # skip comment-only entries ({"_comment": ...})
        action = op.get("action")
        path = op.get("path", "")
        if action == "set-compatible":
            node = dt.find(base, path)
            if node is None:
                raise RecipeError(f"[{i}] set-compatible: node not found: {path!r}")
            dt.set_compatible(node, op["value"])
        elif action == "set-prop":
            node = dt.find(base, path)
            if node is None:
                raise RecipeError(f"[{i}] set-prop: node not found: {path!r}")
            dt.set_prop(node, op["name"], _prop_value(op))
        elif action == "delete-node":
            if not dt.delete_node(base, path):
                if op.get("optional"):
                    log.append(f"skip (absent) {path}")
                    continue
                raise RecipeError(f"[{i}] delete-node: not found: {path!r} "
                                  f"(add \"optional\": true if it may be absent)")
        elif action == "copy-node":
            if donor is None:
                raise RecipeError(f"[{i}] copy-node needs a donor DeviceTree")
            src = dt.find(donor, op["donor_path"])
            dst = dt.find(base, op["to_parent"])
            if src is None or dst is None:
                raise RecipeError(f"[{i}] copy-node: donor {op['donor_path']!r} / "
                                  f"parent {op['to_parent']!r} not found")
            dst.children.append(copy.deepcopy(src))
        else:
            raise RecipeError(f"[{i}] unknown action: {action!r}")
        log.append(f"{action} {path or op.get('to_parent', '')}")
    return log


def merge_bytes(base_dt: bytes, donor_dt: bytes | None, ops: list[dict]) -> tuple[bytes, list[str]]:
    base = dt.parse(base_dt)
    donor = dt.parse(donor_dt) if donor_dt else None
    log = apply(base, donor, ops)
    return dt.serialize(base), log
