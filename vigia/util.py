"""Utilidades de formato de fechas y duraciones (hora local del servidor)."""
from __future__ import annotations

import time
from typing import Optional


def fmt_ts(ts: Optional[float], with_year: bool = False) -> str:
    if not ts:
        return "—"
    return time.strftime("%d/%m/%Y %H:%M" if with_year else "%d/%m %H:%M", time.localtime(ts))


def fmt_date(ts: Optional[float]) -> str:
    return time.strftime("%d/%m/%Y", time.localtime(ts)) if ts else "—"


def human(seconds: Optional[float]) -> str:
    if seconds is None:
        return "—"
    s = int(max(0, seconds))
    if s < 60:
        return f"{s} s"
    m = s // 60
    if m < 60:
        return f"{m} min"
    h, m = divmod(m, 60)
    if h < 48:
        return f"{h} h {m} min" if m else f"{h} h"
    d, h = divmod(h, 24)
    return f"{d} d {h} h" if h else f"{d} d"


def hhmm_to_minutes(value: str) -> int:
    h, m = value.strip().split(":")
    return int(h) * 60 + int(m)


def timeline_stats(rows: list, start: float, end: float, max_gap: float = 3 * 3600) -> dict:
    """
    Estadísticas ponderadas por tiempo a partir de filas {ts, status} ordenadas.
    Cada fila marca el estado desde su ts hasta la siguiente fila (máximo max_gap; el resto cuenta como sin datos).
    La disponibilidad cuenta OK y AVISO como disponible.
    """
    dur = {"ok": 0.0, "warn": 0.0, "crit": 0.0, "unknown": 0.0}
    incidents = 0
    prev = None
    for i, r in enumerate(rows):
        nxt = rows[i + 1]["ts"] if i + 1 < len(rows) else end
        t0 = max(r["ts"], start)
        t1 = min(nxt, end, r["ts"] + max_gap)
        if t1 > t0:
            dur[r["status"]] = dur.get(r["status"], 0.0) + (t1 - t0)
        if r["status"] == "crit" and prev != "crit" and r["ts"] >= start:
            incidents += 1
        prev = r["status"]
    measured = dur["ok"] + dur["warn"] + dur["crit"]
    availability = (dur["ok"] + dur["warn"]) * 100.0 / measured if measured else None
    return {"availability": availability, "crit_seconds": dur["crit"], "incidents": incidents,
            "measured_seconds": measured, "durations": dur}

