# Implantar Vigía en el Ayuntamiento

> **Tiempo estimado:** media jornada la primera vez (más la configuración de comprobaciones, que crece con el tiempo).
> **Cuándo:** a partir de **febrero de 2027**, cuando ya conozcas los servidores (Mes 1 del plan) y tengas una VLAN o red de servidores definida.
> **Coste:** 0 € (software libre propio; una pequeña máquina virtual).

## 0. Arquitectura en el Ayuntamiento

```
                 ┌──────────────────────── VLAN de servidores / gestión ─────────────────────────┐
                 │                                                                               │
  📱 Móvil  ◀── ntfy / Telegram ──┐                                                               │
  📧 Correo ◀──── SMTP ───────────┤   ┌───────────────────────┐   ping/TCP/HTTP/TLS   DC01, DC02, FS01,
  👥 Teams  ◀──── webhook ────────┼───│  VM «vigia» (Debian)  │ ────────────────────▶ PRINT01, firewall,
                                  │   │  python3 -m vigia     │                       sedes remotas, sede web…
  🖥️ Tu PC ── navegador (HTTPS) ──┼──▶│  panel :8088 + SQLite │ ◀── latidos (push) ── copias (Veeam, restic,
                                  │   └───────────────────────┘                       robocopy, disco offline)
                                  │              ▲
                                  │              └── informe horario (HTTPS + token) ── 🪟 Recolector PowerShell
                                  │                                                     en un servidor del dominio
                                  └─────────────────────────────────────────────────────── (AD, parches, discos,
                                                                                             copias, certificados)
```

- **Vigía** (Linux) hace las comprobaciones de red y web, guarda el histórico, muestra el panel y envía los avisos.
- **El recolector** (PowerShell, solo lectura) lee lo que solo Windows puede ver y lo envía cada hora.
- **Las copias** avisan al terminar con un «latido». Si un día no llega, Vigía alerta (aunque la copia haya fallado «en silencio»).

## 1. Crear la máquina virtual

| Parámetro | Valor recomendado |
|---|---|
| Sistema | Debian 12 o 13 (o Ubuntu Server LTS) mínimo, sin entorno gráfico |
| Recursos | 1 vCPU · 1 GB RAM · 16 GB de disco |
| Red | VLAN de **servidores o gestión**, con **IP fija** (p. ej., 10.10.20.40) |
| DNS | Registro `vigia.aytolazubia.local` en el DNS del dominio |
| Hora | NTP contra los controladores de dominio y zona `Europe/Madrid` |
| Copia | Incluir la VM en las copias (o, al menos, `/etc/vigia` y `/var/lib/vigia`) |

> 💡 Puede convivir en la misma VM que GLPI o Uptime Kuma si ya la tienes. Vigía usa muy pocos recursos.

## 2. Instalar

```bash
# En la VM, como root:
apt install -y git
git clone https://github.com/AlejandroEscalona/vigia.git /root/vigia   # o copia la carpeta por SCP
cd /root/vigia
bash despliegue/instalar-debian.sh
```

El instalador:
- crea el usuario de servicio `vigia`;
- copia el programa a `/opt/vigia`;
- crea `/etc/vigia/config.json` a partir del ejemplo;
- deja el **servicio systemd** activado y con medidas de endurecimiento.

## 3. Configurar (`/etc/vigia/config.json`)

```bash
cd /opt/vigia
python3 -m vigia hash-password      # → pega el resultado en web.password_hash
python3 -m vigia token              # → pega el resultado en agent_token
python3 -m vigia token              # → un token distinto por cada comprobación "push"
nano /etc/vigia/config.json         # ajusta IPs, nombres, canales…
runuser -u vigia -- python3 -m vigia check --config /etc/vigia/config.json   # prueba todas las comprobaciones
systemctl restart vigia && journalctl -u vigia -f
```

### Qué vigilar en un ayuntamiento (orden recomendado)

| Prioridad | Comprobación | Tipo | Ejemplo |
|---|---|---|---|
| 1 | **Copias de seguridad** (cada trabajo) | `push` | Latido al terminar Veeam, restic o robocopy |
| 1 | **Controladores de dominio** | `tcp` 389 y 53 | DC01, DC02 |
| 1 | **Servidor de ficheros** | `tcp` 445 | FS01 |
| 1 | **Sede electrónica y web** | `http` + `tls` | Disponibilidad y caducidad del certificado |
| 2 | **Salida a Internet y enlaces de sedes** | `tcp`/`ping` | 8.8.8.8:53, router de Policía y de Cultura |
| 2 | **Recolector** (AD, parches, discos, certificados) | `agent` | Cada hora |
| 2 | **Seguridad del correo** | `dns_mail` | SPF y DMARC del dominio; `expected_spf` para detectar cambios no autorizados |
| 3 | Servicios internos | `http` | GLPI, panel del NAS, consola de copias |
| 3 | Disco del NAS de copias (montado) | `disk` / `file_age` | `/mnt/nas_copias` |
| 3 | **Rotación del disco desconectado** | `push` (192 h) | Latido manual semanal tras cambiar el disco |

**Campos útiles de cada comprobación:**

| Campo | Para qué sirve |
|---|---|
| `interval_min` | Cada cuántos minutos se comprueba |
| `failures_before_alert` | Fallos seguidos necesarios para alertar (2 por defecto en red; evita falsas alarmas) |
| `warn_ms` | Avisar si la respuesta es lenta |
| `keyword` | Texto que debe aparecer en la web (detecta páginas de error que devuelven 200) |
| `warn_days` / `crit_days` | Antelación de los avisos de caducidad de certificados |
| `max_age_hours` | Horas máximas sin latido o sin informe del recolector |
| `enabled: false` | Desactivar temporalmente una comprobación |

## 4. HTTPS para el panel (recomendado)

Pide un certificado a la **CA interna** del dominio (si existe) o crea uno autofirmado:
```bash
openssl req -x509 -newkey rsa:3072 -nodes -days 825 -subj "/CN=vigia.aytolazubia.local" \
  -addext "subjectAltName=DNS:vigia.aytolazubia.local,IP:10.10.20.40" \
  -keyout /etc/vigia/vigia.key -out /etc/vigia/vigia.crt
chown root:vigia /etc/vigia/vigia.* && chmod 640 /etc/vigia/vigia.key
```
Después, en `config.json`: `"tls_cert": "/etc/vigia/vigia.crt"`, `"tls_key": "/etc/vigia/vigia.key"` y `public_url` con `https://`. Reinicia con `systemctl restart vigia`.

## 5. Cortafuegos

| Origen | Destino | Puerto | Motivo |
|---|---|---|---|
| VLAN de gestión (tu PC) | Vigía | 8088/TCP | Panel |
| Servidor del recolector | Vigía | 8088/TCP | Informe horario |
| Servidores de copias | Vigía | 8088/TCP | Latidos |
| Vigía | Servidores y equipos de red | los que se comprueben | Comprobaciones |
| Vigía | Internet | 443/TCP | Notificaciones (Telegram, ntfy), DNS público y webs |

```bash
# Ejemplo con ufw en la VM:
apt install -y ufw
ufw default deny incoming
ufw allow from 10.10.10.0/24 to any port 22,8088 proto tcp   # gestión
ufw allow from 10.10.20.0/24 to any port 8088 proto tcp      # servidores (recolector y latidos)
ufw enable
```
❌ **Nunca publiques el panel de Vigía en Internet.** Para verlo fuera de la oficina, usa la VPN.

## 6. Recolector de Windows

1. Elige un servidor del dominio con **RSAT-AD-PowerShell** (puede ser el de gestión o un controlador de dominio).
2. Crea `C:\Vigia\` y copia `agente\Vigia-Recolector.ps1`.
3. Guarda el `agent_token` en `C:\Vigia\token.txt` y **restringe sus permisos** (solo administradores y la cuenta del recolector).
4. **Prueba manual** (no envía nada):
   ```powershell
   cd C:\Vigia
   .\Vigia-Recolector.ps1 -VigiaUrl https://vigia.aytolazubia.local:8088 -DryRun -Verbose
   ```
5. **Prueba real:**
   ```powershell
   .\Vigia-Recolector.ps1 -VigiaUrl https://vigia.aytolazubia.local:8088 -TokenFile C:\Vigia\token.txt -VeeamServer VEEAM01 -WsbServers FS01
   ```
6. **Tarea programada cada hora** con una cuenta **gMSA** (ver la cabecera del script):
   ```powershell
   .\Registrar-TareaRecolector.ps1 -VigiaUrl https://vigia.aytolazubia.local:8088 -Account 'AYTOLAZUBIA\gmsa-vigia$' -ExtraArgs "-VeeamServer VEEAM01 -WsbServers FS01"
   ```

**Permisos de la cuenta del recolector (mínimo privilegio, ENS):**
- Lectura del Directorio Activo: la tiene cualquier usuario del dominio.
- En cada servidor: grupos locales **«Usuarios de administración remota»** y **«Lectores del registro de eventos»**, y permiso de lectura en WMI `root\cimv2` (Administración de equipos → WMI Control → Seguridad).
- **Nunca** «Admins. del dominio».
- Si algún dato no se puede leer, el informe llega con la lista de errores y Vigía lo marca como **aviso**, sin inventarse un «todo correcto».

## 7. Latidos de las copias

| Origen | Cómo |
|---|---|
| **Veeam** | Trabajo → *Storage → Advanced → Scripts* → «Run the following script after the job»: `powershell.exe -File C:\Vigia\Enviar-Latido.ps1 -Url https://vigia…/api/push/TOKEN -Status ok -Message "Veeam OK"` (y, además, el recolector lee el resultado real de cada trabajo) |
| **robocopy / scripts** | Al final del script: ver el ejemplo en `agente\Enviar-Latido.ps1` (código de salida < 8 = correcto) |
| **restic / Linux** | `ejemplos/copia-restic.sh` (curl al final, con `status=fail` si algo falla) |
| **Disco desconectado** | Comprobación `push` con `max_age_hours: 192`. Tras rotar el disco cada semana, abre la URL del latido desde el móvil o el PC |

## 8. Que Vigía también esté vigilado

- **Latido externo (recomendado):** configura `self_heartbeat.url` con una comprobación gratuita de **healthchecks.io** (periodo 5 min, gracia 10 min). Vigía la llama cada 5 minutos; si deja de hacerlo porque Vigía está caído, la VM apagada, no hay luz o **no hay Internet en el Ayuntamiento**, healthchecks.io te avisa por Telegram o correo.
- `GET /health` devuelve «ok» sin necesidad de iniciar sesión, por si quieres vigilarlo también desde otro sistema interno.
- El **resumen diario de las 8:00** es otra señal de vida: si un día no llega, algo pasa.

## 9. Mantenimiento

| Tarea | Cómo |
|---|---|
| Actualizar | `cd /root/vigia && git pull && cp -r vigia /opt/vigia/ && systemctl restart vigia` |
| Copia de seguridad | `/etc/vigia/config.json` y `/var/lib/vigia/vigia.db`. Con el servicio en marcha, usa `sqlite3 vigia.db ".backup copia.db"` |
| Registros | `journalctl -u vigia --since today` |
| Retención | `retention_days` (400 por defecto) |
| Revisión trimestral | Ajustar umbrales que hayan generado falsas alarmas; añadir servicios nuevos |

## 10. Alternativas de despliegue

- **Docker:** `docker compose up -d --build` con `config.json` junto al `docker-compose.yml` (ver comentarios del fichero).
- **Windows Server:** instala Python 3.12, copia la carpeta y crea una tarea programada «Al iniciar el sistema» con:
  `py -3 -m vigia run --config C:\Vigia\config.json`
  Es más sencillo en Linux; usa Windows solo si no hay otra opción.

## 11. Encaje con el ENS y el Plan Director

| Medida ENS (RD 311/2022) | Cómo ayuda Vigía |
|---|---|
| op.exp.8 Registro de actividad · op.mon.3 Vigilancia | Histórico de estados y registro de notificaciones |
| mp.info.6 Copias de seguridad | Control diario de cada copia; deja evidencia del fallo y de su resolución |
| op.exp.2/3 Configuración y mantenimiento | Parches, sistemas sin soporte, cuentas inactivas y privilegiadas |
| mp.com / mp.s | Disponibilidad de la sede y caducidad de certificados |
| Mejora continua | **Informe trimestral** (`/informe`) para el Comité de Seguridad y Alcaldía |


