"""Informe trimestral de disponibilidad y seguridad (para Alcaldía y como evidencia ENS)."""
from __future__ import annotations

import html
import time
from typing import Optional

from . import STATUS_LABEL
from .util import fmt_date, human

RUNNABLE_SERVICES = {"http", "tcp", "ping"}


def quarter_bounds(label: Optional[str] = None, now: Optional[float] = None):
    now = now or time.time()
    if label:
        y, q = label.upper().replace("T", "Q").split("-Q")
        y, q = int(y), int(q)
    else:
        lt = time.localtime(now)
        y, q = lt.tm_year, (lt.tm_mon - 1) // 3 + 1
    start = time.mktime((y, 3 * (q - 1) + 1, 1, 0, 0, 0, 0, 0, -1))
    ey, em = (y + 1, 1) if q == 4 else (y, 3 * q + 1)
    end = time.mktime((ey, em, 1, 0, 0, 0, 0, 0, -1))
    return f"{y}-T{q}", start, end


def _pct(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:.2f} %"


def build_html(engine, store, label: Optional[str] = None, now: Optional[float] = None) -> str:
    e = html.escape
    now = now or time.time()
    name, start, end = quarter_bounds(label, now)
    until = min(end, now)
    states = store.all_states()
    rows, service_av, total_incidents, total_crit = [], [], 0, 0.0
    for cid in engine.order:
        c = engine.checks[cid]
        st = store.stats(cid, start, until)
        total_incidents += st["incidents"]
        total_crit += st["crit_seconds"]
        if c["type"] in RUNNABLE_SERVICES and st["availability"] is not None:
            service_av.append(st["availability"])
        rows.append((c, st, states.get(cid, {}).get("status", "unknown")))
    avg = sum(service_av) / len(service_av) if service_av else None
    sent = store.count_notifications(start, until)
    backups = [(c, st) for c, st, _ in rows if c.get("group", "").lower().startswith("copia") or "copia" in c.get("name", "").lower()]
    backups_ok = [st["availability"] for _, st in backups if st["availability"] is not None]
    ad_lines = [(c["name"], states.get(c["id"], {}).get("status", "unknown"), states.get(c["id"], {}).get("message", "Sin datos"))
                for c, _, _ in rows if c.get("group") == "Directorio Activo"]

    table = "".join(
        f"<tr><td>{e(c.get('group', ''))}</td><td>{e(c['name'])}</td><td>{_pct(st['availability'])}</td>"
        f"<td>{st['incidents']}</td><td>{human(st['crit_seconds']) if st['crit_seconds'] else '—'}</td>"
        f"<td><span class='badge s-{cur}'>{STATUS_LABEL.get(cur, cur)}</span></td></tr>"
        for c, st, cur in rows
    )
    ad_table = "".join(f"<tr><td>{e(n)}</td><td><span class='badge s-{s}'>{STATUS_LABEL.get(s, s)}</span></td><td>{e(m)}</td></tr>"
                       for n, s, m in ad_lines) or "<tr><td colspan='3'>Sin datos del recolector.</td></tr>"
    texto = (
        f"Durante el periodo {name} ({fmt_date(start)} – {fmt_date(until)}), la disponibilidad media de los servicios "
        f"monitorizados fue del {_pct(avg)}, con {total_incidents} incidencia(s) críticas y un tiempo acumulado en estado "
        f"crítico de {human(total_crit)}. "
        + (f"Las copias de seguridad monitorizadas estuvieron correctas el {_pct(sum(backups_ok) / len(backups_ok))} del tiempo. " if backups_ok else "")
        + f"Se enviaron {sent} notificaciones automáticas. El sistema de monitorización Vigía registra de forma continua "
          f"el estado de los servicios, copias, certificados y Directorio Activo, como evidencia de las medidas de "
          f"explotación y monitorización del Esquema Nacional de Seguridad."
    )
    return f"""
<div class="toolbar noprint"><form method="get"><input name="periodo" value="{e(name)}" size="9"> <button>Ver periodo</button></form>
<button onclick="window.print()">🖨️ Imprimir / guardar PDF</button></div>
<h1>Informe de disponibilidad y seguridad · {e(name)}</h1>
<p class="muted">Periodo: {fmt_date(start)} – {fmt_date(until)} · Generado el {time.strftime('%d/%m/%Y %H:%M', time.localtime(now))}</p>
<div class="kpis">
 <div class="kpi"><b>{_pct(avg)}</b><span>Disponibilidad media de servicios</span></div>
 <div class="kpi"><b>{total_incidents}</b><span>Incidencias críticas</span></div>
 <div class="kpi"><b>{human(total_crit) if total_crit else '0'}</b><span>Tiempo en estado crítico</span></div>
 <div class="kpi"><b>{_pct(sum(backups_ok) / len(backups_ok)) if backups_ok else '—'}</b><span>Copias correctas (tiempo)</span></div>
 <div class="kpi"><b>{sent}</b><span>Notificaciones enviadas</span></div>
</div>
<h2>Detalle por comprobación</h2>
<table><tr><th>Grupo</th><th>Comprobación</th><th>Disponibilidad</th><th>Incidencias</th><th>Tiempo crítico</th><th>Estado actual</th></tr>{table}</table>
<h2>Directorio Activo (situación actual)</h2>
<table><tr><th>Control</th><th>Estado</th><th>Detalle</th></tr>{ad_table}</table>
<h2>Texto sugerido para el informe trimestral</h2>
<div class="quote">{e(texto)}</div>
<p class="muted">La disponibilidad cuenta los estados OK y AVISO como disponibles. Los periodos sin datos no se contabilizan.</p>
"""

