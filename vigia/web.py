"""Servidor web de Vigía: panel, detalle, recolector, notificaciones, informe, ayuda y API."""
from __future__ import annotations

import base64
import hmac
import html
import json
import logging
import ssl
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import STATUS_EMOJI, STATUS_LABEL, STATUS_RANK, __version__, checks, report, worst
from .config import verify_password
from .util import fmt_ts, human

log = logging.getLogger("vigia.web")
e = html.escape
q = urllib.parse.quote

CSS = """
:root{--ok:#2e7d32;--warn:#e0a100;--crit:#c62828;--unknown:#78909c;--bg:#f3f5f8;--panel:#fff;--text:#1d2733;--muted:#5b6b7c;--primary:#1F4E79;--border:#dde3ea}
@media (prefers-color-scheme:dark){:root{--bg:#0f1720;--panel:#17212c;--text:#e6edf3;--muted:#9fb0c2;--border:#2a3746;--primary:#2E75B6}}
*{box-sizing:border-box}body{margin:0;font-family:"Segoe UI",Calibri,Arial,sans-serif;background:var(--bg);color:var(--text);font-size:15px}
header{background:var(--primary);color:#fff;padding:10px 20px;display:flex;gap:18px;align-items:center;flex-wrap:wrap}
header b{font-size:1.1em;margin-right:10px}header a{color:#fff;text-decoration:none;opacity:.9}header a:hover{opacity:1;text-decoration:underline}
main{max-width:1300px;margin:auto;padding:18px}
a{color:inherit}h1{font-size:1.5em;margin:.2em 0}h2{font-size:1.15em;margin-top:1.6em;border-bottom:2px solid var(--border);padding-bottom:4px}
.banner{padding:14px 18px;border-radius:10px;color:#fff;font-weight:600;font-size:1.1em;margin-bottom:8px}
.s-ok{background:var(--ok)}.s-warn{background:var(--warn)}.s-crit{background:var(--crit)}.s-unknown{background:var(--unknown)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:12px}
.card{display:block;text-decoration:none;background:var(--panel);border:1px solid var(--border);border-left:6px solid var(--unknown);border-radius:10px;padding:12px}
.card:hover{box-shadow:0 4px 14px rgba(0,0,0,.12)}.card.ok{border-left-color:var(--ok)}.card.warn{border-left-color:var(--warn)}.card.crit{border-left-color:var(--crit)}
.row{display:flex;justify-content:space-between;gap:8px;align-items:flex-start}
.badge{color:#fff;border-radius:10px;padding:1px 8px;font-size:.75em;font-weight:700;white-space:nowrap}
.msg{margin:6px 0;font-size:.92em}.meta,.muted{color:var(--muted);font-size:.82em}
.spark{display:flex;gap:1px;height:14px;margin-top:8px}.spark i{flex:1;border-radius:1px}
.counts span{margin-right:14px}
table{border-collapse:collapse;width:100%;background:var(--panel);font-size:.9em;margin:8px 0}
th,td{border:1px solid var(--border);padding:6px 8px;text-align:left;vertical-align:top}th{background:var(--bg)}
.panel{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:14px 18px;margin:12px 0}
button,.btn{background:var(--primary);color:#fff;border:none;border-radius:7px;padding:8px 14px;cursor:pointer;font-size:.9em;text-decoration:none;display:inline-block}
pre,code{font-family:Consolas,Menlo,monospace;font-size:.85em}pre{background:#0f1720;color:#e6edf3;padding:10px;border-radius:8px;overflow-x:auto}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:10px;margin:12px 0}
.kpi{background:var(--panel);border:1px solid var(--border);border-radius:10px;padding:12px}.kpi b{display:block;font-size:1.5em;color:var(--primary)}
.kpi span{color:var(--muted);font-size:.85em}.quote{background:var(--panel);border-left:4px solid var(--primary);padding:12px;border-radius:6px}
.toolbar{display:flex;gap:10px;margin-bottom:8px}input{padding:6px;border-radius:6px;border:1px solid var(--border)}
@media print{header,.noprint{display:none}body{background:#fff;color:#000}}
"""


def page(title: str, body: str, app_title: str, refresh: int = 0) -> str:
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
{meta}<title>{e(title)} · Vigía</title><style>{CSS}</style></head><body>
<header><b>🛡️ {e(app_title)}</b><a href="/">Panel</a><a href="/notificaciones">Notificaciones</a><a href="/informe">Informe trimestral</a><a href="/ayuda">Ayuda e integración</a></header>
<main>{body}</main><p class="muted" style="text-align:center">Vigía {__version__} · {time.strftime('%d/%m/%Y %H:%M:%S')}</p></body></html>"""


def _latency(v) -> str:
    return "" if v is None else f"{v:.0f} ms"


def _pct(v) -> str:
    return "—" if v is None else f"{v:.2f} %"


def timeline_svg(rows: list, start: float, end: float) -> str:
    colors = {"ok": "#2e7d32", "warn": "#e0a100", "crit": "#c62828", "unknown": "#78909c"}
    w, h = 1000, 26
    parts = []
    for i, r in enumerate(rows):
        t0 = max(r["ts"], start)
        t1 = min(rows[i + 1]["ts"] if i + 1 < len(rows) else end, end)
        if t1 <= t0:
            continue
        x = (t0 - start) / (end - start) * w
        width = max(1.0, (t1 - t0) / (end - start) * w)
        parts.append(f'<rect x="{x:.1f}" y="0" width="{width:.1f}" height="{h}" fill="{colors.get(r["status"], "#999")}"><title>{e(fmt_ts(r["ts"]))} · {STATUS_LABEL.get(r["status"])}</title></rect>')
    days = "".join(f'<line x1="{d * w / 7:.0f}" y1="0" x2="{d * w / 7:.0f}" y2="{h}" stroke="#fff" stroke-width="1"/>' for d in range(1, 7))
    return f'<svg viewBox="0 0 {w} {h}" width="100%" height="{h}" preserveAspectRatio="none" style="border-radius:6px;background:var(--border)">{"".join(parts)}{days}</svg>'


class Handler(BaseHTTPRequestHandler):
    server_version = "Vigia"

    def log_message(self, fmt, *args):  # registro silencioso (va al logger en nivel debug)
        log.debug("%s %s", self.address_string(), fmt % args)

    @property
    def app(self):
        return self.server.app

    # ── respuestas ───────────────────────────────────────────────
    def _send(self, code: int, body, ctype="text/html; charset=utf-8", headers=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False, indent=1), "application/json; charset=utf-8")

    def _html(self, title, body, refresh=0, code=200):
        self._send(code, page(title, body, self.app.cfg["title"], refresh))

    def _redirect(self, location):
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def _body(self, limit=5 * 1024 * 1024) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("Cuerpo demasiado grande")
        return self.rfile.read(n) if n else b""

    # ── seguridad ────────────────────────────────────────────────
    def _auth(self) -> bool:
        web = self.app.cfg["web"]
        if not web.get("password_hash"):
            return True
        header = self.headers.get("Authorization", "")
        if header.startswith("Basic "):
            try:
                user, _, pwd = base64.b64decode(header[6:]).decode("utf-8").partition(":")
                if hmac.compare_digest(user, web.get("user", "admin")) and verify_password(pwd, web["password_hash"]):
                    return True
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1)  # frena ataques de fuerza bruta
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Vigia", charset="UTF-8"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def _same_origin(self) -> bool:
        origin = self.headers.get("Origin") or self.headers.get("Referer")
        if not origin:
            return True
        return urllib.parse.urlsplit(origin).netloc == self.headers.get("Host")

    # ── enrutado ─────────────────────────────────────────────────
    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def _route(self, method: str):
        u = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(u.path)
        qs = urllib.parse.parse_qs(u.query)
        try:
            if path == "/health":
                return self._send(200, "ok", "text/plain")
            if path.startswith("/api/push/"):
                return self._push(path[len("/api/push/"):], qs, method)
            if path.startswith("/api/agent/") and method == "POST":
                return self._agent(path[len("/api/agent/"):])
            if not self._auth():
                return
            if method == "POST":
                if not self._same_origin():
                    return self._send(403, "Origen no permitido", "text/plain")
                if path.startswith("/api/run/"):
                    cid = path[len("/api/run/"):]
                    self.app.engine.run_now(cid)
                    return self._redirect(f"/check/{q(cid)}")
                if path == "/api/test-notify":
                    self.app.notifier.send("🧪 Prueba de Vigía", "Si recibes este mensaje, el canal de notificación funciona correctamente.",
                                           "crit", "/", force=True)
                    return self._redirect("/notificaciones")
                if path == "/api/summary":
                    title, body = self.app.engine.summary()
                    self.app.notifier.send(title, body, "ok", "/", summary=True)
                    return self._redirect("/notificaciones")
                return self._send(404, "No encontrado", "text/plain")
            if path == "/":
                return self._dashboard()
            if path.startswith("/check/"):
                return self._check(path[len("/check/"):])
            if path.startswith("/agente/"):
                return self._agent_page(path[len("/agente/"):])
            if path == "/notificaciones":
                return self._notifications()
            if path == "/informe":
                label = (qs.get("periodo") or [None])[0]
                return self._html("Informe", report.build_html(self.app.engine, self.app.store, label))
            if path == "/ayuda":
                return self._help()
            if path == "/api/status":
                return self._status_json()
            return self._html("No encontrado", "<h1>Página no encontrada</h1>", code=404)
        except Exception as ex:  # noqa: BLE001
            log.exception("Error atendiendo %s", self.path)
            return self._send(500, f"Error interno: {ex}", "text/plain; charset=utf-8")

    # ── API de integración ───────────────────────────────────────
    def _push(self, token, qs, method):
        status = (qs.get("status") or ["ok"])[0]
        msg = (qs.get("msg") or [""])[0]
        if method == "POST":
            raw = self._body(20_000).decode("utf-8", "replace").strip()
            if raw.startswith("{"):
                try:
                    data = json.loads(raw)
                    status, msg = data.get("status", status), data.get("msg", data.get("message", msg))
                except ValueError:
                    msg = raw
            elif raw:
                msg = raw
        cid = self.app.engine.receive_push(token, status, msg)
        if not cid:
            return self._json(404, {"ok": False, "error": "token desconocido"})
        return self._json(200, {"ok": True, "check": cid})

    def _agent(self, cid):
        c = self.app.engine.checks.get(cid)
        if not c or c["type"] != "agent":
            return self._json(404, {"ok": False, "error": "comprobación de recolector desconocida"})
        expected = c.get("token") or self.app.cfg.get("agent_token")
        if not expected:
            return self._json(403, {"ok": False, "error": "agent_token no configurado en Vigía"})
        if not hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {expected}"):
            time.sleep(1)
            return self._json(401, {"ok": False, "error": "token no válido"})
        payload = json.loads(self._body().decode("utf-8-sig"))
        return self._json(200, self.app.engine.receive_agent(cid, payload))

    def _status_json(self):
        eng, states = self.app.engine, self.app.store.all_states()
        items = [{"id": cid, "name": eng.checks[cid]["name"], "group": eng.checks[cid].get("group"),
                  "status": states.get(cid, {}).get("status") or "unknown", "message": states.get(cid, {}).get("message"),
                  "since": states.get(cid, {}).get("since"), "last": states.get(cid, {}).get("last_ts")} for cid in eng.order]
        return self._json(200, {"overall": worst(i["status"] for i in items), "generated": time.time(), "checks": items})

    # ── páginas ──────────────────────────────────────────────────
    def _dashboard(self):
        eng, store = self.app.engine, self.app.store
        states, now = store.all_states(), time.time()
        statuses = {cid: (states.get(cid) or {}).get("status") or "unknown" for cid in eng.order}
        overall = worst(statuses.values())
        n = {s: list(statuses.values()).count(s) for s in ("crit", "warn", "unknown", "ok")}
        if n["crit"]:
            banner = f"🔴 {n['crit']} problema(s) crítico(s) requieren atención"
        elif n["warn"]:
            banner = f"⚠️ {n['warn']} aviso(s) pendientes de revisar"
        elif n["unknown"]:
            banner = f"❔ Todo correcto salvo {n['unknown']} comprobación(es) sin datos"
        else:
            banner = "✅ Todo en orden"
        groups: dict = {}
        for cid in eng.order:
            groups.setdefault(eng.checks[cid].get("group", "General"), []).append(cid)
        ordered = sorted(groups.items(), key=lambda kv: -max(STATUS_RANK[statuses[c]] for c in kv[1]))
        sections = []
        for gname, ids in ordered:
            ids = sorted(ids, key=lambda c: -STATUS_RANK[statuses[c]])
            cards = []
            for cid in ids:
                c, st, s = eng.checks[cid], states.get(cid) or {}, statuses[cid]
                spark = "".join(f'<i class="s-{x}"></i>' for x in store.recent_statuses(cid, 40))
                av = store.stats(cid, now - 7 * 86400)["availability"]
                since = f"{STATUS_LABEL[s].lower()} desde hace {human(now - st['since'])}" if st.get("since") else "sin datos"
                cards.append(
                    f'<a class="card {s}" href="/check/{q(cid)}"><div class="row"><b>{e(c["name"])}</b>'
                    f'<span class="badge s-{s}">{STATUS_LABEL[s]}</span></div>'
                    f'<div class="msg">{e(st.get("message") or "Esperando la primera comprobación…")}</div>'
                    f'<div class="meta">{since} · 7 días: {"—" if av is None else f"{av:.1f} %"}</div><div class="spark">{spark}</div></a>')
            sections.append(f"<h2>{e(gname)}</h2><div class='grid'>{''.join(cards)}</div>")
        body = (f'<div class="banner s-{overall}">{banner}</div>'
                f'<div class="counts muted"><span>🔴 {n["crit"]} críticos</span><span>⚠️ {n["warn"]} avisos</span>'
                f'<span>❔ {n["unknown"]} sin datos</span><span>✅ {n["ok"]} correctos</span><span>Actualización automática cada 60 s</span></div>'
                + "".join(sections))
        self._html("Panel", body, refresh=60)

    def _check(self, cid):
        eng, store = self.app.engine, self.app.store
        c = eng.checks.get(cid)
        if not c:
            return self._html("No encontrado", "<h1>Comprobación no encontrada</h1>", code=404)
        st, now = store.get_state(cid) or {}, time.time()
        s = st.get("status") or "unknown"
        av = {label: store.stats(cid, now - d * 86400)["availability"] for label, d in (("24 h", 1), ("7 días", 7), ("30 días", 30), ("90 días", 90))}
        rows = store.history(cid, now - 7 * 86400)
        prev = store.history(cid, 0, now - 7 * 86400, limit=1, desc=True)
        target = {k: v for k, v in c.items() if k in ("host", "port", "url", "domain", "path", "pattern", "keyword", "max_age_hours", "warn_days", "crit_days")}
        hist = "".join(
            f"<tr><td>{fmt_ts(r['ts'], True)}</td><td><span class='badge s-{r['status']}'>{STATUS_LABEL[r['status']]}</span></td>"
            f"<td>{e(r['message'] or '')}</td><td>{_latency(r['latency'])}</td></tr>"
            for r in store.history(cid, 0, limit=150, desc=True))
        extra = ""
        if c["type"] == "push":
            base = (self.app.cfg["web"].get("public_url") or f"http://{self.headers.get('Host')}").rstrip("/")
            url = f"{base}/api/push/{c['token']}"
            last = store.pushes(cid, 10)
            extra = (f"<div class='panel'><h2>Cómo informar a esta comprobación</h2><p>Llama a esta URL <b>al terminar la tarea</b> "
                     f"(si no llega en {c['max_age_hours']} h, Vigía avisa):</p><pre>{e(url)}?status=ok&amp;msg=Copia%20correcta</pre>"
                     f"<p>Si la tarea falla, informa del error: <code>?status=fail&amp;msg=descripcion</code></p>"
                     f"<p><b>Linux:</b></p><pre>curl -fsS -m 10 \"{e(url)}?status=ok\" &gt;/dev/null</pre>"
                     f"<p><b>PowerShell:</b></p><pre>Invoke-RestMethod \"{e(url)}?status=ok&amp;msg=Correcto\" | Out-Null</pre>"
                     "<h2>Últimos avisos recibidos</h2><table><tr><th>Fecha</th><th>Estado</th><th>Mensaje</th></tr>"
                     + "".join(f"<tr><td>{fmt_ts(p['ts'], True)}</td><td>{e(p['status'])}</td><td>{e(p['message'] or '')}</td></tr>" for p in last)
                     + "</table></div>")
        elif c["type"] == "virtual":
            extra = f"<p>Dato aportado por el recolector · <a class='btn' href='/agente/{q(c['parent'])}'>Ver informe completo del recolector</a></p>"
        elif c["type"] == "agent":
            extra = f"<p><a class='btn' href='/agente/{q(cid)}'>Ver informe completo del recolector</a></p>"
        run_btn = "" if c["type"] == "virtual" else f"<form method='post' action='/api/run/{q(cid)}' class='noprint'><button>🔄 Comprobar ahora</button></form>"
        body = f"""
<div class="row"><h1>{e(c['name'])}</h1>{run_btn}</div>
<div class="banner s-{s}">{STATUS_EMOJI[s]} {STATUS_LABEL[s]} · {e(st.get('message') or 'Sin datos')}</div>
<p class="muted">Grupo: {e(c.get('group', ''))} · Tipo: {e(c['type'])} · {e(', '.join(f'{k}={v}' for k, v in target.items()))}
 · Cada {c.get('interval_min')} min · Desde: {fmt_ts(st.get('since'), True)} · Última comprobación: {fmt_ts(st.get('last_ts'), True)}</p>
<div class="kpis">{''.join(f'<div class="kpi"><b>{_pct(v)}</b><span>Disponibilidad {k}</span></div>' for k, v in av.items())}</div>
<h2>Últimos 7 días</h2>{timeline_svg((prev + rows), now - 7 * 86400, now)}
{extra}
<h2>Historial (últimos 150 cambios y registros)</h2>
<table><tr><th>Fecha</th><th>Estado</th><th>Detalle</th><th>Latencia</th></tr>{hist}</table>"""
        self._html(c["name"], body, refresh=120)

    def _agent_page(self, cid):
        eng, store = self.app.engine, self.app.store
        c = eng.checks.get(cid)
        rep = store.last_agent_report(cid) if c else None
        if not rep:
            return self._html("Recolector", "<h1>Recolector</h1><p>Aún no se ha recibido ningún informe. Consulta la <a href='/ayuda'>ayuda</a>.</p>")
        p, now = rep["payload"], time.time()
        ad = p.get("ad") or {}

        def tbl(headers, rows):
            if not rows:
                return "<p class='muted'>Sin elementos ✅</p>"
            return ("<table><tr>" + "".join(f"<th>{e(h)}</th>" for h in headers) + "</tr>"
                    + "".join("<tr>" + "".join(f"<td>{e(str(v))}</td>" for v in r) + "</tr>" for r in rows) + "</table>")

        servers = tbl(["Servidor", "Accesible", "Último parche", "Discos (libre)", "Servicios detenidos", "Encendido"], [
            (s.get("name"), "Sí" if s.get("reachable", True) else "NO", f"hace {s.get('last_patch_days')} d" if s.get("last_patch_days") is not None else "—",
             ", ".join(f"{d.get('drive')} {d.get('free_pct', 0):.0f} %" for d in s.get("disks") or []),
             ", ".join(s.get("services_stopped") or []) or "—", f"{s.get('uptime_days')} d" if s.get("uptime_days") is not None else "—")
            for s in p.get("servers") or []])
        backups = tbl(["Trabajo", "Resultado", "Hace", "Detalle"], [
            (b.get("name"), b.get("result"), f"{b.get('age_hours', 0):.0f} h", b.get("detail", "")) for b in p.get("backups") or []])
        certs = tbl(["Servidor", "Certificado", "Días"], [(x.get("server"), x.get("subject"), x.get("days")) for x in p.get("certs") or []])
        users = lambda items: tbl(["Usuario", "Nombre", "Último inicio"], [(u.get("sam"), u.get("name", ""), u.get("last_logon", "")) for u in items])  # noqa: E731
        body = f"""<h1>Informe del recolector · {e(rep['host'])}</h1>
<p class="muted">Recibido: {fmt_ts(rep['ts'], True)} (hace {human(now - rep['ts'])}) · Generado en origen: {e(str(p.get('generated', '')))}</p>
<h2>Servidores</h2>{servers}<h2>Copias de seguridad</h2>{backups}<h2>Certificados de servidores (≤ 60 días)</h2>{certs}
<h2>Directorio Activo</h2>
<div class="kpis"><div class="kpi"><b>{ad.get('users_enabled', '—')}</b><span>Usuarios habilitados</span></div>
<div class="kpi"><b>{len(ad.get('inactive_90') or [])}</b><span>Inactivos &gt; 90 días</span></div>
<div class="kpi"><b>{len(ad.get('domain_admins') or [])}</b><span>Admins. del dominio</span></div>
<div class="kpi"><b>{len(ad.get('computers_unsupported') or [])}</b><span>Equipos sin soporte</span></div>
<div class="kpi"><b>{ad.get('krbtgt_pwd_age_days', '—')}</b><span>Días contraseña krbtgt</span></div></div>
<h2>Cuentas inactivas (&gt; 90 días)</h2>{users(ad.get('inactive_90') or [])}
<h2>Cuentas bloqueadas</h2>{users(ad.get('locked') or [])}
<h2>Miembros de Admins. del dominio</h2>{users(ad.get('domain_admins') or [])}
<h2>Contraseñas que nunca caducan</h2>{users(ad.get('pwd_never_expires') or [])}
<h2>Equipos con Windows sin soporte</h2>{tbl(['Equipo', 'Sistema', 'Versión', 'Servidor'], [(x.get('name'), x.get('os'), x.get('version'), 'Sí' if x.get('server') else 'No') for x in ad.get('computers_unsupported') or []])}
<details><summary>Ver JSON recibido</summary><pre>{e(json.dumps(p, ensure_ascii=False, indent=1))}</pre></details>"""
        self._html("Recolector", body)

    def _notifications(self):
        n = self.app.notifier
        ch = "".join(f"<tr><td>{e(c.name)}</td><td>{e(c.describe())}</td><td>{STATUS_LABEL.get(c.min_severity, c.min_severity)} o superior</td>"
                     f"<td>{'Sí' if c.summary else 'No'}</td></tr>" for c in n.channels) or "<tr><td colspan='4'>No hay canales configurados.</td></tr>"
        nc = self.app.cfg["notifications"]
        qh = nc.get("quiet_hours") or {}
        rows = "".join(f"<tr><td>{fmt_ts(r['ts'], True)}</td><td>{e(r['channel'])}</td><td>{'✅' if r['ok'] else '❌ ' + e(r['error'] or '')}</td>"
                       f"<td><b>{e(r['title'])}</b><br><span class='muted'>{e(r['body'])}</span></td></tr>" for r in self.app.store.notifications(200))
        body = f"""<h1>Notificaciones</h1>
<div class="panel"><h2>Canales</h2><table><tr><th>Nombre</th><th>Destino</th><th>Recibe</th><th>Resumen diario</th></tr>{ch}</table>
<p class="muted">Silencio: {e(qh.get('start', '—'))}–{e(qh.get('end', '—'))} ({'los críticos sí se envían' if qh.get('allow_crit', True) else 'todo silenciado'})
 · Recordatorio de críticos cada {nc.get('reminder_hours_crit')} h · de avisos cada {nc.get('reminder_hours_warn')} h · Resumen diario a las {e(str(nc.get('daily_summary') or '—'))}</p>
<div class="toolbar"><form method="post" action="/api/test-notify"><button>🧪 Enviar prueba a todos los canales</button></form>
<form method="post" action="/api/summary"><button>📋 Enviar el resumen diario ahora</button></form></div></div>
<h2>Registro de envíos (últimos 200)</h2><table><tr><th>Fecha</th><th>Canal</th><th>Resultado</th><th>Mensaje</th></tr>{rows or "<tr><td colspan='4'>Aún no se ha enviado nada.</td></tr>"}</table>"""
        self._html("Notificaciones", body)

    def _help(self):
        eng, cfg = self.app.engine, self.app.cfg
        base = (cfg["web"].get("public_url") or f"http://{self.headers.get('Host')}").rstrip("/")
        pushes = "".join(f"<tr><td>{e(c['name'])}</td><td><code>{e(base)}/api/push/{e(c['token'])}?status=ok</code></td><td>{c['max_age_hours']} h</td></tr>"
                         for c in eng.checks.values() if c["type"] == "push")
        agents = "".join(f"<li><code>POST {e(base)}/api/agent/{e(c['id'])}</code> · cabecera <code>Authorization: Bearer &lt;agent_token&gt;</code></li>"
                         for c in eng.checks.values() if c["type"] == "agent")
        body = f"""<h1>Ayuda e integración</h1>
<div class="panel"><h2>1. Latidos de tareas (copias, scripts)</h2>
<p>Cada tarea programada llama a su URL al terminar. Si la llamada no llega a tiempo, o llega con <code>status=fail</code>, Vigía avisa.</p>
<table><tr><th>Comprobación</th><th>URL</th><th>Máximo sin aviso</th></tr>{pushes or "<tr><td colspan='3'>No hay comprobaciones de tipo push.</td></tr>"}</table></div>
<div class="panel"><h2>2. Recolector de Windows (Directorio Activo, servidores, copias)</h2>
<p>El script <code>agente/Vigia-Recolector.ps1</code> se ejecuta cada hora en un servidor del dominio y envía su informe a:</p><ul>{agents or '<li>No hay comprobaciones de tipo agent.</li>'}</ul>
<pre>.\\Vigia-Recolector.ps1 -VigiaUrl {e(base)} -Token &lt;agent_token&gt; -DryRun   # prueba sin enviar</pre></div>
<div class="panel"><h2>3. Otras integraciones</h2><ul>
<li><code>GET {e(base)}/health</code> → «ok» (sin autenticación), para vigilar que Vigía está vivo desde otro sitio.</li>
<li><code>GET {e(base)}/api/status</code> → estado en JSON (con usuario y contraseña), para la app TIC Toolkit u otros paneles.</li></ul></div>
<div class="panel"><h2>Tipos de comprobación disponibles</h2><p>{', '.join(sorted(checks.RUNNERS))}, push, agent. Configúralas en <code>config.json</code> y reinicia Vigía.</p></div>"""
        self._html("Ayuda", body)


class VigiaServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, app):
        super().__init__(addr, Handler)
        self.app = app


def make_server(app) -> VigiaServer:
    web = app.cfg["web"]
    httpd = VigiaServer((web["host"], int(web["port"])), app)
    if web.get("tls_cert") and web.get("tls_key"):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(web["tls_cert"], web["tls_key"])
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    return httpd




