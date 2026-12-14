"""Canales de notificación (Telegram, ntfy, correo, webhook/Teams, consola) y política de avisos."""
from __future__ import annotations

import json
import logging
import smtplib
import ssl
import time
import urllib.parse
import urllib.request
from email.message import EmailMessage
from typing import Optional

from . import STATUS_RANK
from .util import hhmm_to_minutes

log = logging.getLogger("vigia.notify")


def _post(url: str, data: bytes, headers: dict, timeout: float = 15) -> int:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status


class Channel:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.name = cfg.get("name") or cfg["type"]
        self.min_severity = cfg.get("min_severity", "warn")
        self.summary = cfg.get("summary", True)

    def accepts(self, severity: str) -> bool:
        return STATUS_RANK.get(severity, 1) >= STATUS_RANK.get(self.min_severity, 2)

    def send(self, title: str, body: str, severity: str, url: Optional[str] = None):
        raise NotImplementedError

    def describe(self) -> str:
        return self.cfg["type"]


class Telegram(Channel):
    def send(self, title, body, severity, url=None):
        text = f"{title}\n\n{body}" + (f"\n\n{url}" if url else "")
        data = urllib.parse.urlencode({"chat_id": self.cfg["chat_id"], "text": text[:4000], "disable_web_page_preview": "true"}).encode()
        _post(f"https://api.telegram.org/bot{self.cfg['bot_token']}/sendMessage", data,
              {"Content-Type": "application/x-www-form-urlencoded"})

    def describe(self):
        return f"Telegram (chat {self.cfg.get('chat_id')})"


class Ntfy(Channel):
    PRIORITY = {"crit": "5", "warn": "4", "unknown": "3", "ok": "2"}
    TAGS = {"crit": "rotating_light", "warn": "warning", "unknown": "grey_question", "ok": "white_check_mark"}

    def send(self, title, body, severity, url=None):
        params = {"title": title, "priority": self.PRIORITY.get(severity, "3"), "tags": self.TAGS.get(severity, "")}
        if url:
            params["click"] = url
        base = self.cfg["url"]
        full = base + ("&" if "?" in base else "?") + urllib.parse.urlencode(params)
        headers = {"Content-Type": "text/plain; charset=utf-8"}
        if self.cfg.get("token"):
            headers["Authorization"] = f"Bearer {self.cfg['token']}"
        _post(full, body.encode("utf-8"), headers)

    def describe(self):
        return f"ntfy ({self.cfg.get('url', '').split('?')[0]})"


class Email(Channel):
    def send(self, title, body, severity, url=None):
        c = self.cfg
        msg = EmailMessage()
        msg["Subject"] = title
        msg["From"] = c["from"]
        msg["To"] = ", ".join(c["to"] if isinstance(c["to"], list) else [c["to"]])
        msg.set_content(body + (f"\n\nAbrir Vigía: {url}" if url else "") + "\n\n— Vigía · Informática del Ayuntamiento")
        host, port = c["smtp_host"], int(c.get("smtp_port", 587))
        ctx = ssl.create_default_context()
        server = smtplib.SMTP_SSL(host, port, timeout=20, context=ctx) if c.get("ssl") else smtplib.SMTP(host, port, timeout=20)
        try:
            if not c.get("ssl") and c.get("starttls", True):
                server.starttls(context=ctx)
            if c.get("user"):
                server.login(c["user"], c["password"])
            server.send_message(msg)
        finally:
            try:
                server.quit()
            except Exception:  # noqa: BLE001
                pass

    def describe(self):
        to = self.cfg.get("to")
        return f"Correo → {', '.join(to) if isinstance(to, list) else to}"


class Webhook(Channel):
    def send(self, title, body, severity, url=None):
        fmt = self.cfg.get("format", "generic")
        if fmt == "teams":
            # Formato «Workflows» de Microsoft Teams (tarjeta adaptable).
            color = {"crit": "Attention", "warn": "Warning", "ok": "Good"}.get(severity, "Default")
            card = {
                "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4",
                "body": [{"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Medium", "wrap": True, "color": color},
                         {"type": "TextBlock", "text": body, "wrap": True}],
                "actions": [{"type": "Action.OpenUrl", "title": "Abrir Vigía", "url": url}] if url else [],
            }
            payload = {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}
        elif fmt == "slack":
            payload = {"text": f"*{title}*\n{body}" + (f"\n{url}" if url else "")}
        else:
            payload = {"title": title, "body": body, "severity": severity, "url": url, "ts": time.time()}
        _post(self.cfg["url"], json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"})

    def describe(self):
        return f"Webhook ({self.cfg.get('format', 'generic')})"


class Console(Channel):
    def send(self, title, body, severity, url=None):
        print(f"\n🔔 [{self.name}] {title}\n{body}" + (f"\n{url}" if url else "") + "\n", flush=True)

    def describe(self):
        return "Consola (terminal / journal)"


TYPES = {"telegram": Telegram, "ntfy": Ntfy, "email": Email, "webhook": Webhook, "console": Console}


class Notifier:
    def __init__(self, cfg: dict, store):
        self.cfg = cfg
        self.store = store
        self.channels = [TYPES[c["type"]](c) for c in cfg["notifications"]["channels"]]
        self.public_url = (cfg["web"].get("public_url") or "").rstrip("/")

    def send(self, title: str, body: str, severity: str, path: str = "", summary: bool = False, force: bool = False) -> list:
        url = self.public_url + path if self.public_url and path is not None else None
        results = []
        for ch in self.channels:
            if summary and not ch.summary:
                continue
            if not summary and not force and not ch.accepts(severity):
                continue
            try:
                ch.send(title, body, severity, url)
                ok, err = True, None
            except Exception as e:  # noqa: BLE001
                ok, err = False, str(e)[:300]
                log.warning("Fallo al notificar por %s: %s", ch.name, err)
            self.store.log_notification(ch.name, title, body, ok, err)
            results.append((ch.name, ok, err))
        return results


# ── Política de avisos ──────────────────────────────────────────
def in_quiet_hours(now: float, ncfg: dict) -> bool:
    lt = time.localtime(now)
    if ncfg.get("weekend_quiet") and lt.tm_wday >= 5:
        return True
    q = ncfg.get("quiet_hours") or {}
    if not q.get("start") or not q.get("end"):
        return False
    cur = lt.tm_hour * 60 + lt.tm_min
    start, end = hhmm_to_minutes(q["start"]), hhmm_to_minutes(q["end"])
    return start <= cur < end if start < end else (cur >= start or cur < end)


def decide(status: str, notified_status: Optional[str], last_notified: Optional[float], now: float, ncfg: dict) -> Optional[str]:
    """
    Decide si hay que notificar. Devuelve 'alert', 'reminder', 'recovery' o None.
    - Se notifica cuando el estado difiere del último NOTIFICADO (así, un aviso silenciado de noche sale por la mañana).
    - Recordatorios periódicos mientras siga en mal estado.
    - En horas de silencio solo salen los críticos (si allow_crit) y las recuperaciones de críticos.
    """
    allow_crit = (ncfg.get("quiet_hours") or {}).get("allow_crit", True)
    quiet = in_quiet_hours(now, ncfg)
    if status == "ok":
        if notified_status and notified_status != "ok" and ncfg.get("notify_recovery", True):
            if quiet and not (notified_status == "crit" and allow_crit):
                return None
            return "recovery"
        return None
    if quiet and not (status == "crit" and allow_crit):
        return None
    if notified_status != status:
        return "alert"
    hours = ncfg.get("reminder_hours_crit" if status == "crit" else "reminder_hours_warn") or 0
    if hours and last_notified and now - last_notified >= hours * 3600:
        return "reminder"
    return None

