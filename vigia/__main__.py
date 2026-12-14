"""Línea de órdenes de Vigía.

  python3 -m vigia setup --config config.json   Asistente de configuración (preguntas sencillas)
  python3 -m vigia run --config config.json     Arranca el servicio (panel web + comprobaciones + avisos)
  python3 -m vigia demo                         Demostración con datos de ejemplo (http://127.0.0.1:8088)
  python3 -m vigia check --config config.json   Ejecuta una vez todas las comprobaciones y muestra el resultado
  python3 -m vigia test-notify --config ...     Envía una notificación de prueba a todos los canales
  python3 -m vigia hash-password                Genera el hash de la contraseña del panel
  python3 -m vigia token                        Genera un token aleatorio (para latidos o el recolector)
"""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
import time

from . import STATUS_EMOJI, __version__, checks
from .config import ConfigError, hash_password, load, new_token
from .engine import Engine
from .notify import Notifier
from .store import Store


class App:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        os.makedirs(cfg["data_dir"], exist_ok=True)
        self.store = Store(os.path.join(cfg["data_dir"], "vigia.db"))
        self.notifier = Notifier(cfg, self.store)
        self.engine = Engine(cfg, self.store, self.notifier)


def _serve(app: App):
    from .web import make_server

    web = app.cfg["web"]
    httpd = make_server(app)
    app.engine.start()
    scheme = "https" if web.get("tls_cert") else "http"
    print(f"🛡️  Vigía {__version__} · {len(app.engine.checks)} comprobaciones · panel en {scheme}://{web['host']}:{web['port']}", flush=True)
    if not web.get("password_hash"):
        print("⚠️  El panel NO tiene contraseña (web.password_hash vacío). Úsalo solo en local.", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nDeteniendo Vigía…")
    finally:
        app.engine.stop()
        httpd.server_close()


def main(argv=None):
    p = argparse.ArgumentParser(prog="vigia", description="Vigía · monitorización del Ayuntamiento")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("run", "check", "test-notify"):
        sp = sub.add_parser(name)
        sp.add_argument("--config", "-c", default="config.json")
    d = sub.add_parser("demo")
    d.add_argument("--dir", default="demo")
    d.add_argument("--port", type=int, default=8088)
    s = sub.add_parser("setup")
    s.add_argument("--config", "-c", default="config.json")
    sub.add_parser("hash-password")
    sub.add_parser("token")
    p.add_argument("--debug", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.cmd == "hash-password":
        pw = getpass.getpass("Contraseña del panel: ")
        if pw != getpass.getpass("Repítela: ") or len(pw) < 12:
            sys.exit("Las contraseñas no coinciden o tienen menos de 12 caracteres.")
        print(hash_password(pw))
        return
    if args.cmd == "token":
        print(new_token())
        return
    if args.cmd == "setup":
        from .setup_wizard import run_wizard

        try:
            run_wizard(args.config)
        except (KeyboardInterrupt, EOFError):
            print("\nCancelado: no se ha guardado nada.")
        return
    if args.cmd == "demo":
        from .demo import DEMO_PASSWORD, create_demo, seed_history

        path = create_demo(args.dir, args.port)
        app = App(load(path))
        seed_history(app.store, app.engine, time.time())
        print(f"Modo DEMO · usuario: admin · contraseña: {DEMO_PASSWORD} · configuración: {path}")
        print("Simular una copia correcta:  curl \"http://127.0.0.1:%d/api/push/demo-nas?status=ok&msg=Copia%%20manual\"" % args.port)
        _serve(app)
        return
    try:
        cfg = load(args.config)
    except (ConfigError, FileNotFoundError) as ex:
        sys.exit(f"❌ Configuración: {ex}")
    if args.cmd == "run":
        _serve(App(cfg))
    elif args.cmd == "check":
        for c in cfg["checks"]:
            if c["type"] in checks.RUNNERS and c.get("enabled", True):
                r = checks.run(c)
                print(f"{STATUS_EMOJI[r.status]} {c['id']:<22} {r.message}")
            else:
                print(f"·  {c['id']:<22} ({c['type']}: se evalúa con el servicio en marcha)")
    elif args.cmd == "test-notify":
        app = App(cfg)
        res = app.notifier.send("🧪 Prueba de Vigía", "Si recibes este mensaje, el canal funciona.", "crit", "/", force=True)
        if not res:
            print("No hay canales configurados.")
        for name, ok, err in res:
            print(("✅ " if ok else "❌ ") + name + ("" if ok else f": {err}"))


if __name__ == "__main__":
    main()




