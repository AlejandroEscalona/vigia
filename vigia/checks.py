"""Comprobaciones activas: ping, TCP, HTTP, certificado TLS, seguridad del correo (DNS), disco y antigüedad de ficheros."""
from __future__ import annotations

import glob
import json
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Optional


@dataclass
class Result:
    status: str  # ok | warn | crit | unknown
    message: str
    value: Optional[float] = None
    latency_ms: Optional[float] = None


def _ms(t0: float) -> float:
    return round((time.monotonic() - t0) * 1000, 1)


_UNVERIFIED = ssl._create_unverified_context()  # solo para INSPECCIONAR certificados o comprobar disponibilidad


# ── PING ────────────────────────────────────────────────────────
def check_ping(c: dict) -> Result:
    host = c["host"]
    count = str(int(c.get("count", 3)))
    windows = platform.system().lower().startswith("win")
    cmd = ["ping", "-n" if windows else "-c", count, host]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=int(count) * 4 + 6).stdout
    except subprocess.TimeoutExpired:
        return Result("crit", f"{host}: sin respuesta (tiempo agotado)")
    except FileNotFoundError:
        return Result("unknown", "No se encuentra el comando ping en este servidor")
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*%\s*(?:packet loss|perdidos|loss|pérdida)", out, re.I)
    loss = float(m.group(1).replace(",", ".")) if m else None
    m2 = re.search(r"=\s*[\d.]+/([\d.]+)/", out) or re.search(r"(?:Media|Average)\s*=\s*(\d+)\s*ms", out, re.I)
    rtt = float(m2.group(1)) if m2 else None
    if loss is None:
        return Result("crit" if "unknown host" in out.lower() or "no se pudo" in out.lower() else "unknown",
                      f"{host}: {out.strip().splitlines()[-1] if out.strip() else 'sin salida de ping'}")
    if loss >= 100:
        return Result("crit", f"{host}: no responde a ping", value=loss)
    if loss > 0:
        return Result("warn", f"{host}: {loss:.0f} % de paquetes perdidos", value=loss, latency_ms=rtt)
    return Result("ok", f"{host}: responde" + (f" ({rtt:.1f} ms)" if rtt is not None else ""), value=0, latency_ms=rtt)


# ── TCP ─────────────────────────────────────────────────────────
def check_tcp(c: dict) -> Result:
    host, port = c["host"], int(c["port"])
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=float(c.get("timeout_s", 5))):
            ms = _ms(t0)
    except OSError as e:
        return Result("crit", f"{host}:{port} no accesible ({e})")
    warn_ms = c.get("warn_ms")
    if warn_ms and ms > warn_ms:
        return Result("warn", f"{host}:{port} accesible pero lento ({ms:.0f} ms)", latency_ms=ms)
    return Result("ok", f"{host}:{port} accesible ({ms:.0f} ms)", latency_ms=ms)


# ── HTTP ────────────────────────────────────────────────────────
def _http(url: str, verify: bool, timeout: float, headers: dict):
    ctx = None
    if url.startswith("https://"):
        ctx = ssl.create_default_context() if verify else _UNVERIFIED
    req = urllib.request.Request(url, headers={"User-Agent": "Vigia/1.0 (monitor interno)", **headers})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            return r.status, r.read(200_000), _ms(t0)
    except urllib.error.HTTPError as e:
        return e.code, (e.read(200_000) if e.fp else b""), _ms(t0)


def _is_cert_error(err) -> bool:
    reason = getattr(err, "reason", err)
    return isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(reason)


def check_http(c: dict) -> Result:
    url = c["url"]
    timeout = float(c.get("timeout_s", 10))
    headers = c.get("headers", {})
    note = ""
    try:
        code, body, ms = _http(url, c.get("verify_tls", True), timeout, headers)
    except Exception as e:  # noqa: BLE001
        if not _is_cert_error(e):
            return Result("crit", f"Sin respuesta: {getattr(e, 'reason', e)}")
        # La web responde pero su certificado no es de confianza para este servidor (p. ej., raíz FNMT ausente).
        try:
            code, body, ms = _http(url, False, timeout, headers)
        except Exception as e2:  # noqa: BLE001
            return Result("crit", f"Sin respuesta: {getattr(e2, 'reason', e2)}")
        reason = getattr(e, "reason", e)
        note = f" · certificado no confiable para este servidor ({getattr(reason, 'verify_message', reason)})"
    expect = c.get("expect_status")
    ok_codes = expect if isinstance(expect, list) else ([expect] if expect else None)
    if (ok_codes and code not in ok_codes) or (not ok_codes and not 200 <= code < 400):
        return Result("crit", f"HTTP {code} (se esperaba {ok_codes or '2xx/3xx'})", value=code, latency_ms=ms)
    kw = c.get("keyword")
    if kw and kw.encode("utf-8") not in body:
        return Result("crit", f"HTTP {code}, pero no aparece el texto «{kw}» (¿página de error?)", value=code, latency_ms=ms)
    status = "warn" if note and c.get("warn_untrusted_tls", True) else "ok"
    warn_ms = c.get("warn_ms", 3000)
    if ms > warn_ms:
        status = "warn"
        note += f" · lento (> {warn_ms} ms)"
    return Result(status, f"HTTP {code} en {ms:.0f} ms{note}", value=code, latency_ms=ms)


# ── CERTIFICADO TLS ─────────────────────────────────────────────
def _issuer(cert: dict) -> str:
    parts = {k: v for rdn in cert.get("issuer", ()) for (k, v) in rdn}
    return parts.get("organizationName") or parts.get("commonName") or "emisor desconocido"


def _read_cert(host: str, port: int, timeout: float):
    """Devuelve (notAfter_ts, emisor, confiable, error_confianza)."""
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=timeout) as s, ctx.wrap_socket(s, server_hostname=host) as ss:
            cert = ss.getpeercert()
            return ssl.cert_time_to_seconds(cert["notAfter"]), _issuer(cert), True, None
    except ssl.SSLCertVerificationError as e:
        trust_error = e.verify_message or str(e)
    # No confiable: se lee el certificado sin validar para conocer su caducidad.
    with socket.create_connection((host, port), timeout=timeout) as s, _UNVERIFIED.wrap_socket(s, server_hostname=host) as ss:
        der = ss.getpeercert(binary_form=True)
    decoder = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)
    if decoder is None:
        raise RuntimeError(f"certificado no confiable ({trust_error}) y no se puede decodificar en esta versión de Python")
    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as f:
        f.write(ssl.DER_cert_to_PEM_cert(der))
        path = f.name
    try:
        cert = decoder(path)
    finally:
        os.unlink(path)
    return ssl.cert_time_to_seconds(cert["notAfter"]), _issuer(cert), False, trust_error


def check_tls(c: dict, now: Optional[float] = None) -> Result:
    host = c["host"]
    port = int(c.get("port", 443))
    now = now or time.time()
    try:
        not_after, issuer, trusted, err = _read_cert(host, port, float(c.get("timeout_s", 10)))
    except Exception as e:  # noqa: BLE001
        return Result("crit", f"No se pudo leer el certificado de {host}:{port}: {e}")
    days = int((not_after - now) // 86400)
    fecha = time.strftime("%d/%m/%Y", time.localtime(not_after))
    base = f"Caduca el {fecha} (faltan {days} días) · {issuer}"
    if days < 0:
        return Result("crit", f"¡CADUCADO el {fecha}! · {issuer}", value=days)
    if days <= c.get("crit_days", 10):
        return Result("crit", base, value=days)
    if days <= c.get("warn_days", 30):
        return Result("warn", base, value=days)
    if not trusted and c.get("warn_untrusted", True):
        return Result("warn", f"{base} · no confiable para este servidor: {err}", value=days)
    return Result("ok", base, value=days)


# ── SEGURIDAD DEL CORREO (SPF / DMARC / MX) ─────────────────────
DOH_RESOLVERS = ["https://dns.google/resolve", "https://cloudflare-dns.com/dns-query"]


def _doh(name: str, rtype: str, timeout: float = 8) -> list:
    """Consulta DNS pública por HTTPS; si un resolvedor falla, prueba el siguiente."""
    last_error = None
    for base in DOH_RESOLVERS:
        url = base + "?" + urllib.parse.urlencode({"name": name, "type": rtype})
        req = urllib.request.Request(url, headers={"Accept": "application/dns-json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.load(r)
            return [a.get("data", "").replace('" "', "").strip('"') for a in (data.get("Answer") or [])]
        except Exception as e:  # noqa: BLE001
            last_error = e
    raise RuntimeError(f"ningún resolvedor DNS respondió ({last_error})")


def _system_dns(name: str, rtype: str) -> list:
    """Consulta con el DNS del propio servidor (dig o nslookup). Útil si el firewall bloquea el DNS cifrado."""
    if shutil.which("dig"):
        out = subprocess.run(["dig", "+short", rtype, name], capture_output=True, text=True, timeout=15).stdout
        if rtype == "TXT":
            return ["".join(re.findall(r'"((?:[^"\\]|\\.)*)"', line)) for line in out.splitlines() if line.strip()]
        return [line.strip() for line in out.splitlines() if line.strip()]
    if shutil.which("nslookup"):
        out = subprocess.run(["nslookup", f"-type={rtype}", name], capture_output=True, text=True, timeout=15).stdout
        if rtype == "MX":
            return re.findall(r"mail exchanger\s*=\s*(.+)", out)
        records, cur = [], None
        for line in out.splitlines():  # formato Linux/macOS («text = "…"») y Windows (comillas en líneas siguientes)
            if re.search(r"text\s*=", line):
                if cur:
                    records.append(cur)
                cur = "".join(re.findall(r'"([^"]*)"', line))
            elif cur is not None and line.strip().startswith('"'):
                cur += "".join(re.findall(r'"([^"]*)"', line))
            elif cur and not line.strip():
                records.append(cur)
                cur = None
        if cur:
            records.append(cur)
        return records
    raise RuntimeError("no hay dig ni nslookup en este servidor")


def _dns(name: str, rtype: str) -> list:
    try:
        return _doh(name, rtype)
    except Exception as doh_error:  # noqa: BLE001
        try:
            return _system_dns(name, rtype)
        except Exception as sys_error:  # noqa: BLE001
            raise RuntimeError(f"DNS cifrado: {doh_error} · DNS del sistema: {sys_error}") from sys_error


def check_dns_mail(c: dict) -> Result:
    d = c["domain"]
    try:
        txt = _dns(d, "TXT")
        dmarc = [x for x in _dns("_dmarc." + d, "TXT") if x.lower().startswith("v=dmarc1")]
        mx = _dns(d, "MX")
    except Exception as e:  # noqa: BLE001
        return Result("unknown", f"No se pudo consultar el DNS: {e}")
    spf = [x for x in txt if x.lower().startswith("v=spf1")]
    crit, warn, ok = [], [], []
    if not mx:
        warn.append("sin registros MX")
    if not spf:
        crit.append("sin SPF")
    elif len(spf) > 1:
        crit.append(f"{len(spf)} registros SPF (debe haber uno)")
    elif spf[0].strip().endswith("+all"):
        crit.append("SPF con +all")
    elif spf[0].strip().endswith("~all"):
        warn.append("SPF suave (~all)")
    else:
        ok.append("SPF estricto")
    if not dmarc:
        warn.append("sin DMARC")
    else:
        m = re.search(r"(?:^|;)\s*p\s*=\s*(\w+)", dmarc[0], re.I)
        p = m.group(1).lower() if m else "?"
        (warn if p == "none" else ok).append(f"DMARC p={p}")
    expected = c.get("expected_spf")
    if expected and spf and spf[0].strip() != expected.strip():
        crit.insert(0, f"SPF CAMBIADO → «{spf[0]}»")
    status = "crit" if crit else "warn" if warn else "ok"
    return Result(status, f"{d}: " + ", ".join(crit + warn + ok))


# ── DISCO LOCAL / RUTA MONTADA ──────────────────────────────────
def check_disk(c: dict) -> Result:
    try:
        u = shutil.disk_usage(c["path"])
    except OSError as e:
        return Result("crit", f"{c['path']} no accesible: {e}")
    pct = u.free * 100 / u.total
    pct_txt = f"{pct:.1f}" if pct < 10 else f"{pct:.0f}"
    msg = f"{c['path']}: {pct_txt} % libre ({u.free / 1024 ** 3:.1f} GB de {u.total / 1024 ** 3:.0f} GB)"
    if pct < c.get("crit_pct", 8):
        return Result("crit", msg, value=pct)
    if pct < c.get("warn_pct", 15):
        return Result("warn", msg, value=pct)
    return Result("ok", msg, value=pct)


# ── ANTIGÜEDAD DE FICHEROS (p. ej., copias en una carpeta) ──────
def check_file_age(c: dict, now: Optional[float] = None) -> Result:
    now = now or time.time()
    pattern = os.path.join(c["path"], c.get("pattern", "*"))
    files = [f for f in glob.glob(pattern) if os.path.isfile(f)]
    if not files:
        return Result("crit", f"No hay ficheros que coincidan con {pattern}")
    newest = max(files, key=os.path.getmtime)
    age_h = (now - os.path.getmtime(newest)) / 3600
    size_mb = os.path.getsize(newest) / 1024 ** 2
    msg = f"Último: {os.path.basename(newest)} · hace {age_h:.1f} h · {size_mb:.0f} MB"
    if age_h > c.get("max_age_hours", 26):
        return Result("crit", msg + " · demasiado antiguo", value=age_h)
    if size_mb < c.get("min_size_mb", 0):
        return Result("warn", msg + " · tamaño sospechosamente pequeño", value=age_h)
    return Result("ok", msg, value=age_h)


RUNNERS = {
    "ping": check_ping, "tcp": check_tcp, "http": check_http, "tls": check_tls,
    "dns_mail": check_dns_mail, "disk": check_disk, "file_age": check_file_age,
}


def run(c: dict) -> Result:
    try:
        return RUNNERS[c["type"]](c)
    except Exception as e:  # noqa: BLE001 - una comprobación nunca debe tumbar el servicio
        return Result("unknown", f"Error interno de la comprobación: {e}")





