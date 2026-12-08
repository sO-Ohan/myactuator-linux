"""Datasheet values for MyActuator models (extracted from vendor PDFs, see myactuator-re/research).
The motor's own stored parameters are authoritative; datasheet values are for display and sanity hints only."""
from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=1)
def _models() -> list[dict]:
    with resources.files("rmdsetup").joinpath("data/motor_specs.json").open() as f:
        d = json.load(f)
    m = d["models"] if isinstance(d, dict) else d
    if isinstance(m, dict):
        return [dict(v, model=v.get("model") or k) for k, v in m.items() if isinstance(v, dict)]
    return list(m)


def _norm(s: str) -> str:
    return "".join(ch for ch in s.upper() if ch.isalnum())


def find_spec(name: str | None) -> dict | None:
    """Best datasheet entry for a motor name read from 0xB5 (e.g. 'RMD-X4-P36-36')."""
    if not name:
        return None
    n0 = _norm(name)
    keys = {n0, n0 if n0.startswith("RMD") else "RMD" + n0}
    cands = [m for m in _models() if any(_norm(m.get("model", "")).startswith(k) for k in keys)]
    if not cands:
        cands = [m for m in _models() if any(k.startswith(_norm(m.get("model", ""))) for k in keys)
                 and len(_norm(m["model"])) > 5]
    if not cands:
        return None
    # prefer the plain variant (shortest name, e.g. ...-E over ...-E-L) and entries with more fields filled
    return min(cands, key=lambda m: (len(m.get("model", "")), -sum(v is not None for v in m.values())))
