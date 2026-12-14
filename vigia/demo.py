"""Modo demostración: crea una configuración de ejemplo con datos realistas para ver Vigía funcionando."""
from __future__ import annotations

import json
import os
import random
import time

from .config import hash_password

DEMO_PASSWORD = "vigia-demo"


def demo_report(now: float) -> dict:
    """Informe de ejemplo del recolector (datos ficticios con hallazgos típicos de un ayuntamiento)."""
    ago = lambda d: time.strftime("%Y-%m-%d", time.localtime(now - d * 86400))  # noqa: E731
    return {
        "version": 1, "host": "DC01", "generated": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
        "servers": [
            {"name": "DC01", "reachable": True, "last_patch_days": 12, "uptime_days": 12, "disks": [{"drive": "C:", "free_pct": 61}], "services_stopped": []},
            {"name": "DC02", "reachable": True, "last_patch_days": 75, "uptime_days": 75, "disks": [{"drive": "C:", "free_pct": 38}], "services_stopped": []},
            {"name": "FS01", "reachable": True, "last_patch_days": 75, "uptime_days": 40, "disks": [{"drive": "C:", "free_pct": 40}, {"drive": "D:", "free_pct": 7.5}], "services_stopped": []},
            {"name": "PRINT01", "reachable": True, "last_patch_days": 15, "uptime_days": 15, "disks": [{"drive": "C:", "free_pct": 72}], "services_stopped": []},
        ],
        "backups": [
            {"name": "Veeam · Servidores", "result": "Success", "age_hours": 7},
            {"name": "Windows Server Backup · FS01", "result": "Failed", "age_hours": 31, "detail": "No se pudo acceder al destino \\\\NAS01\\copias"},
        ],
        "certs": [{"server": "PRINT01", "subject": "CN=print01.aytolazubia.local", "days": 22}],
        "ad": {
            "users_enabled": 184,
            "inactive_90": [{"sam": "rafael.moreno", "name": "Rafael Moreno Prieto", "last_logon": ago(210)},
                            {"sam": "becario.2024", "name": "Becario prácticas 2024", "last_logon": ago(400)},
                            {"sam": "david.ruiz", "name": "David Ruiz Medina", "last_logon": ago(140)}],
            "locked": [{"sam": "lucia.martin", "name": "Lucía Martín Ruiz", "last_logon": ago(0)}],
            "domain_admins": [{"sam": "admin", "name": "Administrador"}, {"sam": "soporte.proveedor", "name": "Soporte Proveedor Externo"},
                              {"sam": "adm.tecnico", "name": "Técnico Informático (admin)"}, {"sam": "adm.antiguo", "name": "Antiguo administrador"}],
            "pwd_never_expires": [{"sam": "admin"}, {"sam": "soporte.proveedor"}, {"sam": "svc_escaner"}, {"sam": "krbtgt"}],
            "computers_unsupported": [
                {"name": "PC-INTV-01", "os": "Windows 10 Pro", "version": "10.0 (19045)", "server": False},
                {"name": "PC-OAC-02", "os": "Windows 10 Pro", "version": "10.0 (19045)", "server": False},
                {"name": "PC-DEP-01", "os": "Windows 10 Pro", "version": "10.0 (19045)", "server": False},
                {"name": "DC02", "os": "Windows Server 2016 Standard", "version": "10.0 (14393)", "server": True},
                {"name": "FS01", "os": "Windows Server 2016 Standard", "version": "10.0 (14393)", "server": True},
            ],
            "computers_total": 142,
            "krbtgt_pwd_age_days": 1450,
        },
    }


def create_demo(directory: str, port: int = 8088) -> str:
    """Crea demo/config.json si no existe. Devuelve la ruta."""
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, "config.json")
    if os.path.exists(path):
        return path
    cfg = {
        "title": "Vigía · Ayuntamiento (DEMO)",
        "data_dir": ".",
        "web": {"host": "127.0.0.1", "port": port, "user": "admin", "password_hash": hash_password(DEMO_PASSWORD),
                "public_url": f"http://127.0.0.1:{port}"},
        "agent_token": "demo-token-recolector",
        "notifications": {
            "channels": [{"type": "console", "name": "Consola", "min_severity": "warn"}],
            "quiet_hours": {"start": "", "end": ""},
            "daily_summary": "",
            "reminder_hours_crit": 4,
        },
        "checks": [
            {"id": "sede-web", "name": "Sede electrónica (ejemplo: www.boe.es)", "group": "Servicios al ciudadano", "type": "http",
             "url": "https://www.boe.es", "warn_ms": 4000, "warn_untrusted_tls": False},
            {"id": "sede-cert", "name": "Certificado de la sede (ejemplo)", "group": "Certificados", "type": "tls", "host": "www.boe.es",
             "warn_days": 30, "crit_days": 10, "warn_untrusted": False},
            {"id": "correo", "name": "Seguridad del correo (ejemplo: gmail.com)", "group": "Correo", "type": "dns_mail", "domain": "gmail.com"},
            {"id": "internet", "name": "Salida a Internet (DNS 8.8.8.8)", "group": "Red", "type": "tcp", "host": "8.8.8.8", "port": 53},
            {"id": "ping-cloudflare", "name": "Ping a Internet (1.1.1.1)", "group": "Red", "type": "ping", "host": "1.1.1.1"},
            {"id": "dc02-ldap", "name": "DC02 · LDAP (simulado: caído)", "group": "Servidores", "type": "tcp", "host": "192.0.2.11",
             "port": 389, "timeout_s": 2, "interval_min": 1},
            {"id": "disco-vigia", "name": "Disco del servidor Vigía", "group": "Servidores", "type": "disk", "path": "/"},
            {"id": "copia-nas", "name": "Copia nocturna al NAS", "group": "Copias de seguridad", "type": "push", "token": "demo-nas", "max_age_hours": 26},
            {"id": "copia-restic", "name": "Copia restic de ficheros", "group": "Copias de seguridad", "type": "push", "token": "demo-restic", "max_age_hours": 26},
            {"id": "recolector", "name": "Recolector de DC01", "group": "Recolector", "type": "agent", "max_age_hours": 26},
        ],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return path


def seed_history(store, engine, now: float):
    """Rellena 30 días de historial sintético para que el panel y el informe tengan contenido."""
    if store.get_meta("demo_seeded"):
        return
    rnd = random.Random(42)
    outages = {"sede-web": [(12, 3.0, 0.7), (4, 10.5, 0.25)], "internet": [(20, 2.0, 1.5)], "ping-cloudflare": [(20, 2.0, 1.5)]}
    for cid in ("sede-web", "sede-cert", "correo", "internet", "ping-cloudflare", "disco-vigia", "dc02-ldap"):
        t = now - 30 * 86400
        while t < now - 600:
            status, msg = "ok", "Correcto"
            for day, hour, dur in outages.get(cid, []):
                start = now - day * 86400 + hour * 3600
                if start <= t < start + dur * 3600:
                    status, msg = "crit", "Sin respuesta (incidencia simulada)"
            if cid == "dc02-ldap" and t > now - 3 * 3600:
                status, msg = "crit", "192.0.2.11:389 no accesible (simulado)"
            store.add_result(cid, t, status, msg, None, rnd.uniform(15, 120) if status == "ok" else None)
            t += 1800
    for d in range(30, 0, -1):
        store.add_push("copia-restic", now - d * 86400 + 2.5 * 3600, "ok", "restic: 1.2 GB añadidos")
        if d >= 2:
            store.add_push("copia-nas", now - d * 86400 + 1 * 3600, "ok", "Copia completada")
    store.add_push("copia-restic", now - 7 * 3600, "ok", "restic: 0.8 GB añadidos")
    store.set_meta("demo_seeded", "1")
    engine.receive_agent("recolector", demo_report(now - 2 * 3600), now - 2 * 3600)

