import base64
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigia import agent_rules, checks, worst  # noqa: E402
from vigia.checks import Result  # noqa: E402
from vigia.config import ConfigError, hash_password, normalize, verify_password  # noqa: E402
from vigia.demo import demo_report  # noqa: E402
from vigia.engine import Engine  # noqa: E402
from vigia.notify import decide, in_quiet_hours  # noqa: E402
from vigia.store import Store  # noqa: E402
from vigia.util import human, timeline_stats  # noqa: E402


def local_ts(h, m=0, day=14):
    return time.mktime((2027, 1, day, h, m, 0, 0, 0, -1))  # 14/01/2027 es jueves


class FakeNotifier:
    def __init__(self):
        self.sent = []
        self.channels = []

    def send(self, title, body, severity, path="", summary=False, force=False):
        self.sent.append((title, severity))
        return []


def make_engine(checks_cfg, ncfg=None):
    cfg = normalize({"checks": checks_cfg, "notifications": ncfg or {"quiet_hours": {"start": "", "end": ""}, "daily_summary": ""}})
    store = Store(":memory:")
    notifier = FakeNotifier()
    eng = Engine(cfg, store, notifier)
    eng.async_notify = False
    return eng, store, notifier


class TestPolicy(unittest.TestCase):
    N = {"quiet_hours": {"start": "22:00", "end": "07:30", "allow_crit": True}, "reminder_hours_crit": 4,
         "reminder_hours_warn": 24, "notify_recovery": True}

    def test_quiet_hours_cross_midnight(self):
        self.assertTrue(in_quiet_hours(local_ts(23, 30), self.N))
        self.assertTrue(in_quiet_hours(local_ts(6, 0), self.N))
        self.assertFalse(in_quiet_hours(local_ts(12, 0), self.N))
        self.assertTrue(in_quiet_hours(local_ts(12, 0, day=16), {"weekend_quiet": True}))  # sábado

    def test_decide(self):
        day = local_ts(10)
        self.assertEqual("alert", decide("crit", None, None, day, self.N))
        self.assertIsNone(decide("crit", "crit", day, day + 3600, self.N))
        self.assertEqual("reminder", decide("crit", "crit", day, day + 5 * 3600, self.N))
        self.assertEqual("alert", decide("warn", "crit", day, day + 60, self.N))  # baja de gravedad
        self.assertEqual("recovery", decide("ok", "crit", day, day + 60, self.N))
        self.assertIsNone(decide("ok", None, None, day, self.N))
        night = local_ts(23)
        self.assertIsNone(decide("warn", None, None, night, self.N))   # aviso silenciado de noche
        self.assertEqual("alert", decide("crit", None, None, night, self.N))  # crítico sí
        self.assertEqual("alert", decide("warn", None, None, local_ts(8), self.N))  # sale por la mañana


class TestEngine(unittest.TestCase):
    def test_confirmation_and_notifications(self):
        eng, store, notifier = make_engine([{"id": "srv", "name": "Servidor", "type": "tcp", "host": "x", "port": 1, "failures_before_alert": 2}])
        t = local_ts(10)
        eng.record("srv", Result("ok", "bien"), t)
        eng.record("srv", Result("crit", "caído"), t + 60)
        self.assertEqual("ok", store.get_state("srv")["status"])  # primer fallo: pendiente de confirmar
        self.assertEqual([], notifier.sent)
        eng.record("srv", Result("crit", "caído"), t + 120)
        self.assertEqual("crit", store.get_state("srv")["status"])
        self.assertEqual(1, len(notifier.sent))
        self.assertIn("CRÍTICO", notifier.sent[0][0])
        eng.record("srv", Result("ok", "bien"), t + 600)
        self.assertIn("RECUPERADO", notifier.sent[-1][0])
        stats = store.stats("srv", t, t + 900)
        self.assertEqual(1, stats["incidents"])

    def test_push_heartbeat(self):
        eng, store, notifier = make_engine([{"id": "copia", "name": "Copia", "type": "push", "token": "abc", "max_age_hours": 26}])
        now = local_ts(10)
        self.assertEqual("unknown", eng.eval_push(eng.checks["copia"], now).status)
        self.assertIsNone(eng.receive_push("malo", "ok", "", now))
        self.assertEqual("copia", eng.receive_push("abc", "ok", "bien", now))
        self.assertEqual("ok", store.get_state("copia")["status"])
        self.assertEqual("crit", eng.eval_push(eng.checks["copia"], now + 27 * 3600).status)
        eng.receive_push("abc", "fail", "disco lleno", now + 28 * 3600)
        self.assertIn("ERROR", store.get_state("copia")["message"])

    def test_self_heartbeat(self):
        import http.server

        hits = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            eng, _, _ = make_engine([])
            eng.cfg["self_heartbeat"] = {"url": f"http://127.0.0.1:{srv.server_address[1]}/ping/abc", "every_min": 5}
            now = local_ts(10)
            eng._self_heartbeat(now)
            eng._self_heartbeat(now + 60)        # demasiado pronto: no se repite
            eng._self_heartbeat(now + 5 * 60)    # a los 5 minutos, sí
            self.assertEqual(["/ping/abc", "/ping/abc"], hits)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_agent_report(self):
        eng, store, _ = make_engine([{"id": "rec", "name": "Recolector", "type": "agent"}])
        now = local_ts(10)
        res = eng.receive_agent("rec", demo_report(now), now)
        self.assertGreater(res["evaluated"], 8)
        st = store.all_states()
        self.assertEqual("crit", st["rec.servidores_disco"]["status"])       # FS01 D: 7,5 %
        self.assertEqual("crit", st["rec.copias"]["status"])                 # WSB fallida
        self.assertEqual("crit", st["rec.ad_so_sin_soporte"]["status"])      # servidores 2016
        self.assertEqual("warn", st["rec.ad_admins"]["status"])              # 4 > 3
        self.assertEqual("warn", st["rec.ad_nunca_caduca"]["status"])        # krbtgt excluido
        self.assertEqual("ok", st["rec"]["status"])
        self.assertEqual("crit", eng.eval_agent(eng.checks["rec"], now + 30 * 3600).status)


class TestRulesAndUtils(unittest.TestCase):
    def test_rules_ok(self):
        r = agent_rules.evaluate({"servers": [{"name": "A", "disks": [{"drive": "C:", "free_pct": 50}], "last_patch_days": 3}],
                                  "backups": [{"name": "B", "result": "Success", "age_hours": 2}], "ad": {"domain_admins": [{"sam": "a"}]}})
        self.assertTrue(all(x.status == "ok" for x in r.values()), r)

    def test_timeline(self):
        rows = [{"ts": 0, "status": "ok"}, {"ts": 900, "status": "crit"}, {"ts": 1000, "status": "ok"}]
        st = timeline_stats(rows, 0, 1000 * 10)
        self.assertEqual(1, st["incidents"])
        self.assertAlmostEqual(99.0, st["availability"], places=1)
        self.assertEqual("2 h 5 min", human(7500))

    def test_worst(self):
        self.assertEqual("crit", worst(["ok", "warn", "crit"]))
        self.assertEqual("warn", worst(["ok", "unknown", "warn"]))

    def test_config(self):
        with self.assertRaises(ConfigError):
            normalize({"checks": [{"id": "a", "type": "nope"}]})
        with self.assertRaises(ConfigError):
            normalize({"checks": [{"id": "a", "type": "tcp", "host": "x"}]})  # falta port
        cfg = normalize({"checks": [{"id": "a", "type": "http", "url": "http://x"}]})
        self.assertEqual(5, cfg["checks"][0]["interval_min"])
        h = hash_password("una-contraseña-larga")
        self.assertTrue(verify_password("una-contraseña-larga", h))
        self.assertFalse(verify_password("otra", h))


class TestChecksLocal(unittest.TestCase):
    def test_tcp_and_disk(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        self.assertEqual("ok", checks.run({"type": "tcp", "host": "127.0.0.1", "port": port}).status)
        srv.close()
        self.assertEqual("crit", checks.run({"type": "tcp", "host": "127.0.0.1", "port": port, "timeout_s": 1}).status)
        self.assertIn(checks.run({"type": "disk", "path": "/"}).status, ("ok", "warn", "crit"))

    def test_file_age(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual("crit", checks.run({"type": "file_age", "path": d}).status)
            open(os.path.join(d, "copia.bak"), "w").write("x")
            self.assertEqual("ok", checks.run({"type": "file_age", "path": d, "pattern": "*.bak"}).status)


class TestWizard(unittest.TestCase):
    def test_wizard_generates_valid_config(self):
        from unittest import mock

        from vigia.config import load
        from vigia.setup_wizard import run_wizard

        answers = iter(["", "", "", "contraseña-larga-123", "contraseña-larga-123", "data",
                        "1", "DC01", "10.10.20.10", "389",
                        "3", "Sede", "https://sede.ejemplo.es", "", "s",
                        "4", "Copia nocturna", "26",
                        "6", "0", "4", "s", "https://hc-ping.com/ejemplo"])
        fake_input = lambda *_: next(answers)  # noqa: E731
        with tempfile.TemporaryDirectory() as d, mock.patch("builtins.input", fake_input), \
                mock.patch("vigia.setup_wizard.getpass.getpass", fake_input), \
                mock.patch("sys.stdout", new_callable=lambda: open(os.devnull, "w")):
            path = os.path.join(d, "config.json")
            run_wizard(path)
            cfg = load(path)
        types = [c["type"] for c in cfg["checks"]]
        self.assertEqual(["tcp", "http", "tls", "push", "agent"], types)
        self.assertTrue(cfg["agent_token"])
        self.assertEqual("https://hc-ping.com/ejemplo", cfg["self_heartbeat"]["url"])
        self.assertTrue(verify_password("contraseña-larga-123", cfg["web"]["password_hash"]))


class TestWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from vigia.__main__ import App
        from vigia.config import normalize as norm
        from vigia.web import make_server

        cls.tmp = tempfile.TemporaryDirectory()
        cfg = norm({"data_dir": cls.tmp.name, "agent_token": "tok-agente",
                    "web": {"host": "127.0.0.1", "port": 0, "user": "admin", "password_hash": hash_password("secreto-largo-123")},
                    "notifications": {"channels": [{"type": "console"}], "daily_summary": "", "quiet_hours": {"start": "", "end": ""}},
                    "checks": [{"id": "copia", "name": "Copia", "type": "push", "token": "tok-copia"},
                               {"id": "rec", "name": "Recolector", "type": "agent"},
                               {"id": "web", "name": "Web local", "type": "tcp", "host": "127.0.0.1", "port": 9}]})
        cls.app = App(cfg)
        cls.app.engine.async_notify = False
        cls.httpd = make_server(cls.app)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.auth = {"Authorization": "Basic " + base64.b64encode(b"admin:secreto-largo-123").decode()}

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def get(self, path, headers=None, data=None, method=None):
        req = urllib.request.Request(self.base + path, headers=headers or {}, data=data, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    def test_endpoints(self):
        self.assertEqual((200, "ok"), self.get("/health"))
        self.assertEqual(401, self.get("/")[0])
        code, body = self.get("/api/push/tok-copia?status=ok&msg=bien")
        self.assertEqual(200, code)
        self.assertEqual("copia", json.loads(body)["check"])
        self.assertEqual(404, self.get("/api/push/desconocido")[0])
        payload = json.dumps(demo_report(time.time())).encode("utf-8")
        self.assertEqual(401, self.get("/api/agent/rec", {"Authorization": "Bearer malo"}, payload, "POST")[0])
        code, body = self.get("/api/agent/rec", {"Authorization": "Bearer tok-agente", "Content-Type": "application/json"}, payload, "POST")
        self.assertEqual(200, code, body)
        for path in ("/", "/check/copia", "/check/rec.copias", "/agente/rec", "/notificaciones", "/informe", "/ayuda"):
            code, body = self.get(path, self.auth)
            self.assertEqual(200, code, path + " → " + body[:300])
        code, body = self.get("/api/status", self.auth)
        data = json.loads(body)
        self.assertEqual("crit", data["overall"])
        code, _ = self.get("/api/test-notify", self.auth, b"", "POST")
        self.assertIn(code, (200, 303))
        self.assertTrue(any(n["title"].startswith("🧪") for n in self.app.store.notifications()))


if __name__ == "__main__":
    unittest.main()







