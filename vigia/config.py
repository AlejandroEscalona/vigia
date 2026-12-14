"""Carga y validación de la configuración (config.json) y utilidades de contraseñas/tokens."""
from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import os
import secrets

CHECK_TYPES = {"ping", "tcp", "http", "tls", "dns_mail", "push", "agent", "disk", "file_age"}

# Intervalo por defecto (minutos) de cada tipo de comprobación.
DEFAULT_INTERVAL = {
    "ping": 2, "tcp": 2, "http": 5, "tls": 720, "dns_mail": 1440,
    "push": 5, "agent": 10, "disk": 15, "file_age": 60,
}
REQUIRED = {
    "ping": ["host"], "tcp": ["host", "port"], "http": ["url"], "tls": ["host"], "dns_mail": ["domain"],
    "push": ["token"], "agent": [], "disk": ["path"], "file_age": ["path"],
}
# Fallos consecutivos antes de alertar (evita avisos por cortes de un segundo).
DEFAULT_FAILS = {"ping": 2, "tcp": 2, "http": 2}

DEFAULTS = {
    "title": "Vigía · Ayuntamiento",
    "data_dir": "data",
    "history_every_min": 10,
    "retention_days": 400,
    "workers": 16,
    "web": {
        "host": "127.0.0.1",
        "port": 8088,
        "user": "admin",
        "password_hash": "",
        "tls_cert": "",
        "tls_key": "",
        "public_url": "",
    },
    "agent_token": "",
    # «¿Quién vigila al vigilante?»: Vigía llama a esta URL externa cada pocos minutos (p. ej., healthchecks.io).
    # Si deja de llamar (Vigía caído, sin luz o sin Internet), el servicio externo te avisa.
    "self_heartbeat": {"url": "", "every_min": 5},
    "notifications": {
        "channels": [],
        "quiet_hours": {"start": "22:00", "end": "07:30", "allow_crit": True},
        "weekend_quiet": False,
        "reminder_hours_crit": 4,
        "reminder_hours_warn": 24,
        "daily_summary": "08:00",
        "notify_recovery": True,
    },
    "checks": [],
}


class ConfigError(Exception):
    pass


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def normalize(raw: dict, base_dir: str = ".") -> dict:
    cfg = _merge(DEFAULTS, raw)
    ids = set()
    for c in cfg["checks"]:
        cid = c.get("id")
        if not cid:
            raise ConfigError("Todas las comprobaciones necesitan un 'id'.")
        if "." in cid or "/" in cid:
            raise ConfigError(f"El id {cid!r} no puede contener '.' ni '/'.")
        if cid in ids:
            raise ConfigError(f"id duplicado: {cid!r}")
        ids.add(cid)
        t = c.get("type")
        if t not in CHECK_TYPES:
            raise ConfigError(f"{cid}: tipo desconocido {t!r}. Tipos válidos: {', '.join(sorted(CHECK_TYPES))}")
        for f in REQUIRED[t]:
            if f not in c:
                raise ConfigError(f"{cid}: falta el campo obligatorio {f!r}")
        c.setdefault("name", cid)
        c.setdefault("group", "General")
        c.setdefault("enabled", True)
        c.setdefault("interval_min", DEFAULT_INTERVAL[t])
        c.setdefault("failures_before_alert", DEFAULT_FAILS.get(t, 1))
        if t in ("push", "agent"):
            c.setdefault("max_age_hours", 26)
    tokens = [c["token"] for c in cfg["checks"] if c["type"] == "push"]
    if len(tokens) != len(set(tokens)):
        raise ConfigError("Hay tokens de push duplicados.")
    for ch in cfg["notifications"]["channels"]:
        if ch.get("type") not in ("telegram", "ntfy", "email", "webhook", "console"):
            raise ConfigError(f"Canal de notificación desconocido: {ch.get('type')!r}")
        ch.setdefault("name", ch["type"])
        ch.setdefault("min_severity", "warn")
        ch.setdefault("summary", True)
    dd = cfg["data_dir"]
    if not os.path.isabs(dd):
        cfg["data_dir"] = os.path.normpath(os.path.join(base_dir, dd))
    return cfg


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        try:
            raw = json.load(f)
        except json.JSONDecodeError as e:
            raise ConfigError(f"{path}: JSON no válido (línea {e.lineno}, columna {e.colno}): {e.msg}") from e
    return normalize(raw, os.path.dirname(os.path.abspath(path)))


def hash_password(password: str, iterations: int = 200_000) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, digest = stored.split("$")
    except (ValueError, AttributeError):
        return False
    if algo != "pbkdf2_sha256":
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt), int(iterations))
    return hmac.compare_digest(dk, base64.b64decode(digest))


def new_token() -> str:
    return secrets.token_urlsafe(24)


