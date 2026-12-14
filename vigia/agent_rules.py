"""Evaluación del informe del recolector (Directorio Activo, servidores, copias y certificados)."""
from __future__ import annotations

from .checks import Result

# (id de regla, nombre visible, grupo del panel)
RULES = [
    ("servidores_alcance", "Servidores accesibles", "Servidores"),
    ("servidores_disco", "Espacio en disco de servidores", "Servidores"),
    ("servidores_parches", "Parches de servidores", "Servidores"),
    ("servidores_servicios", "Servicios críticos", "Servidores"),
    ("copias", "Trabajos de copia de seguridad", "Copias de seguridad"),
    ("certificados", "Certificados en servidores", "Certificados"),
    ("ad_inactivos", "Cuentas inactivas (> 90 días)", "Directorio Activo"),
    ("ad_bloqueados", "Cuentas bloqueadas", "Directorio Activo"),
    ("ad_admins", "Miembros de Admins. del dominio", "Directorio Activo"),
    ("ad_nunca_caduca", "Contraseñas que nunca caducan", "Directorio Activo"),
    ("ad_so_sin_soporte", "Equipos con Windows sin soporte", "Directorio Activo"),
    ("ad_krbtgt", "Antigüedad de la contraseña krbtgt", "Directorio Activo"),
]

DEFAULT_LIMITS = {
    "disk_warn_pct": 15, "disk_crit_pct": 8,
    "patch_warn_days": 35, "patch_crit_days": 60,
    "backup_max_age_hours": 26,
    "cert_warn_days": 30, "cert_crit_days": 10,
    "max_domain_admins": 3,
    "locked_warn": 3, "locked_crit": 10,
    "krbtgt_warn_days": 365,
    "ignore_never_expires": ["krbtgt"],
}

OK_RESULTS = {"success", "correcto", "ok", "éxito", "exito", "completed"}


def _names(items, key="sam", n=6) -> str:
    names = [str(i.get(key, "?")) if isinstance(i, dict) else str(i) for i in items]
    extra = f" y {len(names) - n} más" if len(names) > n else ""
    return ", ".join(names[:n]) + extra


def evaluate(report: dict, limits: dict = None) -> dict:
    """Convierte el informe JSON del recolector en resultados por regla. Solo evalúa lo que el informe incluye."""
    L = {**DEFAULT_LIMITS, **(limits or {})}
    out = {}

    servers = report.get("servers")
    if servers is not None:
        down = [s.get("name", "?") for s in servers if not s.get("reachable", True)]
        out["servidores_alcance"] = (
            Result("crit", "No accesibles: " + ", ".join(down), value=len(down)) if down
            else Result("ok", f"{len(servers)} servidores accesibles", value=0))

        crit, warn = [], []
        for s in servers:
            for d in s.get("disks") or []:
                pct = d.get("free_pct")
                if pct is None:
                    continue
                label = f"{s.get('name')} {d.get('drive', '')} {pct:.1f} %" if pct < 10 else f"{s.get('name')} {d.get('drive', '')} {pct:.0f} %"
                if pct < L["disk_crit_pct"]:
                    crit.append(label)
                elif pct < L["disk_warn_pct"]:
                    warn.append(label)
        out["servidores_disco"] = (
            Result("crit", "Espacio crítico: " + ", ".join(crit + warn), value=len(crit)) if crit
            else Result("warn", "Espacio bajo: " + ", ".join(warn), value=len(warn)) if warn
            else Result("ok", f"Todos los discos por encima del {L['disk_warn_pct']} % libre", value=0))

        crit, warn = [], []
        for s in servers:
            days = s.get("last_patch_days")
            if days is None:
                continue
            label = f"{s.get('name')} ({days} d)"
            if days > L["patch_crit_days"]:
                crit.append(label)
            elif days > L["patch_warn_days"]:
                warn.append(label)
        out["servidores_parches"] = (
            Result("crit", "Sin parchear: " + ", ".join(crit + warn), value=len(crit)) if crit
            else Result("warn", "Parches atrasados: " + ", ".join(warn), value=len(warn)) if warn
            else Result("ok", f"Todos parcheados en los últimos {L['patch_warn_days']} días", value=0))

        stopped = [f"{s.get('name')}: {', '.join(s['services_stopped'])}" for s in servers if s.get("services_stopped")]
        out["servidores_servicios"] = (
            Result("crit", "Servicios detenidos → " + " · ".join(stopped), value=len(stopped)) if stopped
            else Result("ok", "Todos los servicios vigilados están en ejecución", value=0))

    backups = report.get("backups")
    if backups is not None:
        crit, warn, oks = [], [], []
        for b in backups:
            res = str(b.get("result", "")).lower()
            age = b.get("age_hours")
            label = f"{b.get('name')}"
            if res not in OK_RESULTS and res != "warning":
                crit.append(f"{label}: {b.get('result')}" + (f" ({b['detail']})" if b.get("detail") else ""))
            elif age is not None and age > L["backup_max_age_hours"]:
                crit.append(f"{label}: última hace {age:.0f} h")
            elif res == "warning":
                warn.append(f"{label}: con avisos")
            else:
                oks.append(label)
        if not backups:
            out["copias"] = Result("warn", "El recolector no encontró ningún trabajo de copia")
        else:
            out["copias"] = (
                Result("crit", " · ".join(crit + warn), value=len(crit)) if crit
                else Result("warn", " · ".join(warn), value=len(warn)) if warn
                else Result("ok", f"{len(oks)} trabajo(s) correctos: {', '.join(oks)}", value=0))

    certs = report.get("certs")
    if certs is not None:
        crit, warn = [], []
        for c in certs:
            days = c.get("days")
            if days is None:
                continue
            label = f"{c.get('server')} · {c.get('subject', '')} ({days} d)"
            if days <= L["cert_crit_days"]:
                crit.append(label)
            elif days <= L["cert_warn_days"]:
                warn.append(label)
        out["certificados"] = (
            Result("crit", "Caducan ya: " + " · ".join(crit + warn), value=len(crit)) if crit
            else Result("warn", "Caducan pronto: " + " · ".join(warn), value=len(warn)) if warn
            else Result("ok", f"{len(certs)} certificados revisados; ninguno caduca en {L['cert_warn_days']} días", value=0))

    ad = report.get("ad")
    if ad:
        inactive = ad.get("inactive_90") or []
        out["ad_inactivos"] = (
            Result("warn", f"{len(inactive)} cuentas habilitadas sin uso: {_names(inactive)}", value=len(inactive)) if inactive
            else Result("ok", "Ninguna cuenta habilitada inactiva", value=0))

        locked = ad.get("locked") or []
        n = len(locked)
        out["ad_bloqueados"] = (
            Result("crit", f"{n} cuentas bloqueadas a la vez (¿ataque de contraseñas?): {_names(locked)}", value=n) if n >= L["locked_crit"]
            else Result("warn", f"{n} cuentas bloqueadas: {_names(locked)}", value=n) if n >= L["locked_warn"]
            else Result("ok", f"{n} cuenta(s) bloqueada(s)" + (f": {_names(locked)}" if n else ""), value=n))

        admins = ad.get("domain_admins") or []
        out["ad_admins"] = (
            Result("warn", f"{len(admins)} miembros (máximo recomendado {L['max_domain_admins']}): {_names(admins)}", value=len(admins))
            if len(admins) > L["max_domain_admins"]
            else Result("ok", f"{len(admins)} miembros: {_names(admins)}", value=len(admins)))

        ignore = {x.lower() for x in L["ignore_never_expires"]}
        never = [u for u in (ad.get("pwd_never_expires") or []) if str(u.get("sam", u) if isinstance(u, dict) else u).lower() not in ignore]
        out["ad_nunca_caduca"] = (
            Result("warn", f"{len(never)} cuentas: {_names(never)}", value=len(never)) if never
            else Result("ok", "Ninguna cuenta con contraseña sin caducidad", value=0))

        unsup = ad.get("computers_unsupported") or []
        servers_unsup = [c for c in unsup if c.get("server")]
        out["ad_so_sin_soporte"] = (
            Result("crit", f"{len(unsup)} equipos ({len(servers_unsup)} servidores): {_names(unsup, 'name')}", value=len(unsup)) if servers_unsup
            else Result("warn", f"{len(unsup)} equipos: {_names(unsup, 'name')}", value=len(unsup)) if unsup
            else Result("ok", "Todos los equipos con Windows soportado", value=0))

        days = ad.get("krbtgt_pwd_age_days")
        if days is not None:
            out["ad_krbtgt"] = (
                Result("warn", f"Cambiada hace {days} días (recomendado: rotarla al menos una vez al año)", value=days)
                if days > L["krbtgt_warn_days"]
                else Result("ok", f"Cambiada hace {days} días", value=days))
    return out


