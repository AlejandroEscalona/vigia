"""Motor: planifica comprobaciones, aplica la confirmación de fallos, guarda el historial y dispara notificaciones."""
from __future__ import annotations

import hmac
import logging
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from . import STATUS_EMOJI, STATUS_LABEL, STATUS_RANK, agent_rules, checks
from .checks import Result
from .notify import decide
from .util import fmt_ts, hhmm_to_minutes, human

log = logging.getLogger("vigia.engine")


class Engine:
    def __init__(self, cfg: dict, store, notifier, clock=time.time):
        self.cfg = cfg
        self.store = store
        self.notifier = notifier
        self.clock = clock
        self.ncfg = cfg["notifications"]
        self.checks = {}
        self.order = []
        for c in cfg["checks"]:
            if not c.get("enabled", True):
                continue
            self._add(c)
            if c["type"] == "agent":
                wanted = c.get("rules")
                for rid, name, group in agent_rules.RULES:
                    if wanted and rid not in wanted:
                        continue
                    self._add({"id": f"{c['id']}.{rid}", "name": name, "group": group, "type": "virtual",
                               "parent": c["id"], "failures_before_alert": 1, "interval_min": 0})
        self._running = set()
        self._last_run = {}
        self._lock = threading.RLock()
        self._pool = ThreadPoolExecutor(max_workers=int(cfg.get("workers", 16)), thread_name_prefix="check")
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.async_notify = True  # en los tests se pone a False para notificar de forma síncrona
        self._last_heartbeat = 0.0

    def _self_heartbeat(self, now: float):
        hb = self.cfg.get("self_heartbeat") or {}
        url = hb.get("url")
        if not url or now - self._last_heartbeat < float(hb.get("every_min", 5)) * 60:
            return
        self._last_heartbeat = now

        def send():
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Vigia"}), timeout=15) as r:
                    r.read(100)
            except Exception as e:  # noqa: BLE001
                log.warning("No se pudo enviar el latido externo de Vigía: %s", e)

        if self.async_notify:
            threading.Thread(target=send, daemon=True).start()
        else:
            send()

    def _dispatch(self, *args):
        if self.async_notify:
            threading.Thread(target=self.notifier.send, args=args, daemon=True).start()
        else:
            self.notifier.send(*args)

    def _add(self, c):
        self.checks[c["id"]] = c
        self.order.append(c["id"])

    # ── ciclo principal ──────────────────────────────────────────
    def start(self):
        self._thread = threading.Thread(target=self._loop, name="vigia-engine", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._pool.shutdown(wait=False)

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Error en el ciclo del motor")
            self._stop.wait(5)

    def tick(self):
        now = self.clock()
        for cid in self.order:
            c = self.checks[cid]
            t = c["type"]
            last = self._last_run.get(cid, 0)
            if t in checks.RUNNERS:
                if cid not in self._running and now - last >= c["interval_min"] * 60:
                    self._last_run[cid] = now
                    self._running.add(cid)
                    self._pool.submit(self._run_async, c)
            elif t in ("push", "agent") and now - last >= 60:
                self._last_run[cid] = now
                (self.eval_push if t == "push" else self.eval_agent)(c, now)
        self._daily_tasks(now)
        self._self_heartbeat(now)

    def _run_async(self, c):
        try:
            self.record(c["id"], checks.run(c))
        except Exception:  # noqa: BLE001
            log.exception("Error en la comprobación %s", c["id"])
        finally:
            self._running.discard(c["id"])

    def run_now(self, cid: str) -> Optional[Result]:
        c = self.checks.get(cid)
        if not c:
            return None
        now = self.clock()
        if c["type"] in checks.RUNNERS:
            r = checks.run(c)
            self.record(cid, r)
            return r
        if c["type"] == "push":
            return self.eval_push(c, now)
        if c["type"] == "agent":
            return self.eval_agent(c, now)
        return None

    # ── registro de un resultado ─────────────────────────────────
    def record(self, cid: str, r: Result, now: Optional[float] = None):
        now = now or self.clock()
        c = self.checks[cid]
        with self._lock:
            st = self.store.get_state(cid) or {}
            prev = st.get("status")
            fails = (st.get("fails") or 0) + 1 if r.status != "ok" else 0
            status, message = r.status, r.message
            threshold = int(c.get("failures_before_alert", 1))
            if r.status != "ok" and fails < threshold and prev in (None, "ok"):
                # Fallo aún sin confirmar: se mantiene el estado anterior.
                status = prev or "unknown"
                message = f"{r.message} (fallo {fails}/{threshold}, pendiente de confirmar)"
            changed = status != prev
            since = now if changed or not st.get("since") else st["since"]
            row_due = now - (st.get("row_ts") or 0) >= self.cfg.get("history_every_min", 10) * 60
            if changed or r.status != st.get("raw_status") or row_due:
                self.store.add_result(cid, now, status, message, r.value, r.latency_ms)
                row_ts = now
            else:
                row_ts = st.get("row_ts")
            notified_status, last_notified = st.get("notified_status"), st.get("last_notified")
            prev_notified = notified_status
            kind = decide(status, notified_status, last_notified, now, self.ncfg)
            prev_since = st.get("since") or now
            if kind:
                notified_status, last_notified = status, now
            self.store.save_state(cid, {
                "status": status, "raw_status": r.status, "since": since, "last_ts": now, "row_ts": row_ts,
                "message": message, "fails": fails, "notified_status": notified_status, "last_notified": last_notified,
            })
        if changed:
            log.info("%s: %s → %s · %s", cid, prev, status, message)
        if kind:
            self._notify(kind, c, status, message, since, prev_since, now, prev_notified)

    def _notify(self, kind, c, status, message, since, prev_since, now, prev_notified=None):
        name = c["name"]
        if kind == "recovery":
            title = f"✅ RECUPERADO · {name}"
            body = f"{message}\nDuración de la incidencia: {human(now - prev_since)}"
            severity = prev_notified or "warn"  # llega a los mismos canales que recibieron el aviso
        elif kind == "reminder":
            title = f"{STATUS_EMOJI[status]} SIGUE {STATUS_LABEL[status]} · {name}"
            body = f"{message}\nDesde: {fmt_ts(since)} (hace {human(now - since)})"
            severity = status
        else:
            title = f"{STATUS_EMOJI[status]} {STATUS_LABEL[status]} · {name}"
            body = f"{message}\nGrupo: {c.get('group', '')} · {fmt_ts(now)}"
            severity = status
        self._dispatch(title, body, severity, f"/check/{c['id']}")

    # ── latidos (push) ───────────────────────────────────────────
    def receive_push(self, token: str, status: str = "ok", message: str = "", now: Optional[float] = None) -> Optional[str]:
        now = now or self.clock()
        for c in self.checks.values():
            if c["type"] == "push" and hmac.compare_digest(str(c["token"]), str(token)):
                ok = str(status).lower() in ("ok", "up", "success", "0", "true", "correcto")
                self.store.add_push(c["id"], now, "ok" if ok else "fail", (message or "")[:500])
                self.eval_push(c, now)
                return c["id"]
        return None

    def eval_push(self, c: dict, now: float) -> Result:
        last = self.store.last_push(c["id"])
        if not last:
            r = Result("unknown", "Todavía no ha informado nunca. Configura el envío al terminar la tarea.")
        else:
            age = now - last["ts"]
            detail = f": {last['message']}" if last.get("message") else ""
            if last["status"] != "ok":
                r = Result("crit", f"La tarea informó de un ERROR hace {human(age)}{detail}")
            elif age > c["max_age_hours"] * 3600:
                r = Result("crit", f"Sin confirmación desde hace {human(age)} (máximo {c['max_age_hours']} h)")
            else:
                r = Result("ok", f"Último aviso correcto hace {human(age)}{detail}")
        self.record(c["id"], r, now)
        return r

    # ── recolector (agente) ──────────────────────────────────────
    def receive_agent(self, cid: str, payload: dict, now: Optional[float] = None) -> dict:
        now = now or self.clock()
        c = self.checks.get(cid)
        if not c or c["type"] != "agent":
            raise KeyError(cid)
        host = str(payload.get("host", "?"))
        self.store.add_agent_report(cid, now, host, payload)
        results = agent_rules.evaluate(payload, c.get("limits"))
        for rid, r in results.items():
            vid = f"{cid}.{rid}"
            if vid in self.checks:
                self.record(vid, r, now)
        self.eval_agent(c, now)
        return {"ok": True, "check": cid, "evaluated": len(results)}

    def eval_agent(self, c: dict, now: float) -> Result:
        last = self.store.last_agent_report(c["id"])
        if not last:
            r = Result("unknown", "El recolector aún no ha enviado ningún informe.")
        else:
            age = now - last["ts"]
            errors = (last.get("payload") or {}).get("errors") or []
            if age > c["max_age_hours"] * 3600:
                r = Result("crit", f"El recolector de {last['host']} no informa desde hace {human(age)}")
            elif errors:
                r = Result("warn", f"Informe de {last['host']} hace {human(age)} con {len(errors)} error(es): " + " · ".join(map(str, errors))[:400])
            else:
                r = Result("ok", f"Último informe de {last['host']} hace {human(age)}")
        self.record(c["id"], r, now)
        return r

    # ── tareas diarias: resumen y limpieza ───────────────────────
    def _daily_tasks(self, now: float):
        lt = time.localtime(now)
        today = time.strftime("%Y-%m-%d", lt)
        hhmm = self.ncfg.get("daily_summary")
        if hhmm and self.store.get_meta("last_summary") != today and lt.tm_hour * 60 + lt.tm_min >= hhmm_to_minutes(hhmm):
            self.store.set_meta("last_summary", today)
            title, body = self.summary(now)
            self._dispatch(title, body, "ok", "/", True)
        if self.store.get_meta("last_purge") != today:
            self.store.set_meta("last_purge", today)
            self.store.purge(int(self.cfg.get("retention_days", 400)))

    def summary(self, now: Optional[float] = None):
        now = now or self.clock()
        states = self.store.all_states()
        bad = [(cid, states[cid]) for cid in self.order if cid in states and states[cid]["status"] != "ok"]
        bad.sort(key=lambda x: -STATUS_RANK.get(x[1]["status"], 1))
        n_ok = sum(1 for cid in self.order if states.get(cid, {}).get("status") == "ok")
        title = f"📋 Resumen diario Vigía · {time.strftime('%d/%m/%Y', time.localtime(now))}"
        if not bad:
            body = f"Todo en orden ✅ ({n_ok} comprobaciones correctas)."
        else:
            lines = [f"{STATUS_EMOJI[s['status']]} {self.checks[cid]['name']}: {s['message']} (desde {fmt_ts(s['since'])})" for cid, s in bad]
            body = f"{len(bad)} con incidencias · {n_ok} correctas\n\n" + "\n".join(lines)
        return title, body










