"""Parameter export/import as XLSX ("Parameter" | "Value", vendor-style names) or JSON."""
from __future__ import annotations

from pathlib import Path

from .params import BY_KEY, GROUPS, PARAMS


def export_xlsx(data: dict, path: str | Path) -> None:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "params"
    ws.append(["Parameter", "Value", "Index", "Group", "Key"])
    info = data.get("info", {})
    ws.append(["Motor ID", data.get("motor_id"), "", "info", "motor_id"])
    ws.append(["Motor Name", info.get("name", ""), "0xB5", "info", "name"])
    for g in GROUPS:
        for key, val in data["params"].get(g, {}).items():
            p = BY_KEY[key]
            ws.append([p.name, val, f"0x{p.idx:02X}", g, key])
    wb.save(path)


def import_xlsx(path: str | Path) -> dict[str, dict[str, float]]:
    """Return {group: {key: value}} matched by key column, else by vendor parameter name."""
    from openpyxl import load_workbook
    by_name = {p.name: p for p in PARAMS}
    out: dict[str, dict[str, float]] = {}
    ws = load_workbook(path, data_only=True).active
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or row[1] is None:
            continue
        key = row[4] if len(row) > 4 else None
        p = BY_KEY.get(key) if key else by_name.get(str(row[0]).strip())
        if p is None:
            continue
        try:
            out.setdefault(p.group, {})[p.key] = float(row[1])
        except (TypeError, ValueError):
            continue
    return out
