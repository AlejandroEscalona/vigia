"""Asistente de configuración: genera config.json haciendo preguntas sencillas (pensado para principiantes)."""
from __future__ import annotations

import getpass
import json
import os
import re
import secrets
import socket
import sys

from .config import hash_password, new_token, normalize

KNOWN_PORTS = [
    ("389", "Directorio Activo / controlador de dominio (LDAP)"),
    ("53", "DNS"),
    ("445", "Carpetas compartidas / servidor de ficheros (SMB)"),
    ("3389", "Escritorio remoto"),
    ("443", "Web segura (HTTPS)"),
    ("80", "Web (HTTP)"),
    ("9100", "Impresora"),
]


def _ask(question: str, default: str = "", required: bool = False) -> str:
    while True:
        hint = f" [{default}]" if default else ""
        value = input(f"  {question}{hint}: ").strip()
        if not value:
            value = default
        if value or not required:
            return value
        print("    ⚠️  Este dato es obligatorio.")


def _ask_int(question: str, default: int) -> int:
    while True:
        value = _ask(question, str(default))
        if value.isdigit():
            return int(value)
        print("    ⚠️  Escribe solo un número.")


def _yes(question: str, default: bool = True) -> bool:
    value = _ask(question + (" (S/n)" if default else " (s/N)"), "").lower()
    return default if not value else value.startswith("s")


def _password() -> str:
    reader = getpass.getpass if sys.stdin.isatty() else input
    while True:
        pw = reader("  Contraseña para entrar al panel (mínimo 12 caracteres): ")
        if len(pw) < 12:
            print("    ⚠️  Demasiado corta.")
            continue
        if reader("  Repítela: ") != pw:
            print("    ⚠️  No coinciden.")
            continue
        return pw


def _slug(text: str, used: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", text.lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))).strip("-")[:30] or "comprobacion"
    cid, n = base, 2
    while cid in used:
        cid, n = f"{base}-{n}", n + 1
    used.add(cid)
    return cid


def run_wizard(path: str):
    print("\n🛡️  Asistente de configuración de Vigía")
    print("   Pulsa Intro para aceptar el valor entre [corchetes]. Puedes repetir el asistente cuando quieras.\n")
    if os.path.exists(path) and not _yes(f"Ya existe {path}. ¿Sobrescribirlo?", False):
        print("Cancelado: no se ha cambiado nada.")
        return

    print("① Datos generales")
    title = _ask("Nombre que aparecerá en el panel", "Vigía · Ayuntamiento de La Zubia")
    port = _ask_int("Puerto del panel web", 8088)
    host_name = socket.gethostname().split(".")[0].lower()
    public_url = _ask("Dirección con la que abrirás el panel desde tu PC", f"http://{host_name}:{port}")
    password = _password()
    data_dir = _ask("Carpeta donde guardar los datos", "/var/lib/vigia" if sys.platform.startswith("linux") else "data")

    checks, used, pushes = [], set(), []
    agent_token = ""
    print("\n② Qué quieres vigilar. Añade tantas cosas como quieras; empieza por lo importante.")
    while True:
        print("\n   1) Un servidor (comprobar que un servicio responde: dominio, ficheros, DNS…)")
        print("   2) Un equipo de red que responda a ping (router, switch, enlace de una sede)")
        print("   3) Una web (sede electrónica, web municipal, GLPI…)")
        print("   4) Una copia de seguridad u otra tarea programada (latido)")
        print("   5) La seguridad del correo del dominio (SPF/DMARC)")
        print("   6) El recolector de Windows (Directorio Activo, parches, discos…)")
        print("   0) He terminado")
        option = _ask("Opción", "0")
        if option == "0":
            break
        if option == "1":
            name = _ask("Nombre (p. ej. «DC01 · Directorio Activo»)", required=True)
            host = _ask("IP o nombre del servidor (p. ej. 10.10.20.10)", required=True)
            print("    Puertos habituales: " + " · ".join(f"{p}={d}" for p, d in KNOWN_PORTS))
            p = _ask_int("Puerto", 389)
            checks.append({"id": _slug(name, used), "name": name, "group": "Servidores", "type": "tcp", "host": host, "port": p})
        elif option == "2":
            name = _ask("Nombre (p. ej. «Router de la Policía Local»)", required=True)
            host = _ask("IP del equipo", required=True)
            checks.append({"id": _slug(name, used), "name": name, "group": "Red", "type": "ping", "host": host})
        elif option == "3":
            name = _ask("Nombre (p. ej. «Sede electrónica»)", required=True)
            url = _ask("Dirección completa (empieza por https://)", required=True)
            if not url.startswith("http"):
                url = "https://" + url
            keyword = _ask("Texto que debe aparecer en la página (opcional, ayuda a detectar páginas de error)")
            c = {"id": _slug(name, used), "name": name, "group": "Servicios al ciudadano", "type": "http", "url": url}
            if keyword:
                c["keyword"] = keyword
            checks.append(c)
            if url.startswith("https://") and _yes("¿Vigilar también la caducidad de su certificado?"):
                host = url.split("/")[2].split(":")[0]
                checks.append({"id": _slug("cert " + name, used), "name": f"Certificado · {name}", "group": "Certificados",
                               "type": "tls", "host": host, "warn_days": 30, "crit_days": 10})
        elif option == "4":
            name = _ask("Nombre (p. ej. «Copia nocturna de servidores»)", required=True)
            hours = _ask_int("¿Cada cuántas horas como máximo debe avisar? (diaria = 26, semanal = 192)", 26)
            token = new_token()
            cid = _slug(name, used)
            checks.append({"id": cid, "name": name, "group": "Copias de seguridad", "type": "push", "token": token, "max_age_hours": hours})
            pushes.append((name, f"{public_url.rstrip('/')}/api/push/{token}?status=ok"))
        elif option == "5":
            domain = _ask("Dominio del correo (p. ej. ayto-lazubia.es)", required=True)
            checks.append({"id": _slug("correo " + domain, used), "name": f"Seguridad del correo · {domain}", "group": "Correo",
                           "type": "dns_mail", "domain": domain})
        elif option == "6":
            if any(c["type"] == "agent" for c in checks):
                print("    Ya está añadido.")
                continue
            agent_token = new_token()
            checks.append({"id": "recolector", "name": "Recolector de Windows", "group": "Recolector", "type": "agent", "max_age_hours": 3})
        else:
            print("    ⚠️  Opción no válida.")
            continue
        print(f"    ✅ Añadido. Llevas {len(checks)} comprobación(es).")

    if data_dir.startswith("/var/lib") or sys.platform.startswith("linux"):
        checks.append({"id": "disco-vigia", "name": "Disco del servidor Vigía", "group": "Servidores", "type": "disk", "path": "/"})

    print("\n③ ¿Cómo quieres recibir los avisos?")
    print("   1) Telegram   2) ntfy (app de avisos para el móvil)   3) Correo   4) Solo en pantalla (para probar)")
    channel_opt = _ask("Opción", "1")
    channels = []
    if channel_opt == "1":
        print("    Crea el bot con @BotFather en Telegram (te dará el token) y escríbele un mensaje.")
        print("    Después abre https://api.telegram.org/bot<TOKEN>/getUpdates y busca \"chat\":{\"id\": …}")
        channels.append({"type": "telegram", "name": "Telegram", "bot_token": _ask("Token del bot", required=True),
                         "chat_id": _ask("chat_id", required=True), "min_severity": "warn", "summary": True})
    elif channel_opt == "2":
        topic = "vigia-" + secrets.token_hex(6)
        print(f"    Instala la app ntfy y suscríbete al tema: {topic}")
        channels.append({"type": "ntfy", "name": "Móvil (ntfy)", "url": f"https://ntfy.sh/{topic}", "min_severity": "warn", "summary": True})
    elif channel_opt == "3":
        channels.append({"type": "email", "name": "Correo", "smtp_host": _ask("Servidor de correo (SMTP)", required=True),
                         "smtp_port": _ask_int("Puerto", 25), "starttls": _yes("¿Usa STARTTLS?", False),
                         "from": _ask("Remitente", required=True), "to": [_ask("Destinatario", required=True)],
                         "min_severity": "warn", "summary": True})
    else:
        channels.append({"type": "console", "name": "Pantalla", "min_severity": "warn"})
    quiet = _yes("¿Silencio por la noche (22:00–07:30, salvo lo crítico)?")
    print("\n④ ¿Quién vigila al vigilante? Si Vigía se apaga o el Ayuntamiento se queda sin Internet, no podrá avisarte.")
    print("   Crea una comprobación gratuita en https://healthchecks.io (cada 5 min, gracia 10 min) y pega aquí su URL.")
    heartbeat = _ask("URL de latido externo (opcional, Intro para omitir)")

    cfg = {
        "title": title, "data_dir": data_dir,
        "web": {"host": "0.0.0.0", "port": port, "user": "admin", "password_hash": hash_password(password), "public_url": public_url},
        "agent_token": agent_token,
        "self_heartbeat": {"url": heartbeat, "every_min": 5},
        "notifications": {"channels": channels,
                          "quiet_hours": {"start": "22:00", "end": "07:30", "allow_crit": True} if quiet else {"start": "", "end": ""},
                          "daily_summary": "08:00"},
        "checks": checks,
    }
    normalize(json.loads(json.dumps(cfg)))  # valida antes de guardar
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(path, 0o640)
    except OSError:
        pass

    print(f"\n✅ Configuración guardada en {path} con {len(checks)} comprobaciones.\n")
    print("   Usuario del panel: admin (y la contraseña que has elegido)")
    if pushes:
        print("\n   📌 URLs de latido: cada tarea debe llamar a la suya al terminar:")
        for name, url in pushes:
            print(f"     · {name}:\n       {url}")
    if agent_token:
        print(f"\n   📌 Token del recolector (guárdalo en C:\\Vigia\\token.txt del servidor Windows):\n     {agent_token}")
    print("\n   Siguientes pasos:")
    print(f"     1. Probar las comprobaciones:   python3 -m vigia check --config {path}")
    print(f"     2. Probar los avisos:           python3 -m vigia test-notify --config {path}")
    print(f"     3. Arrancar:                    python3 -m vigia run --config {path}   (o: systemctl restart vigia)")



