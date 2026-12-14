# Notificaciones de Vigía

## 1. Qué avisos vas a recibir

| Aviso | Ejemplo real del mensaje | Cuándo |
|---|---|---|
| 🔴 **CRÍTICO** | `🔴 CRÍTICO · Copia nocturna al NAS` — *Sin confirmación desde hace 30 h (máximo 26 h)* | Algo está caído o en peligro: servidor que no responde, copia fallida o ausente, sede caída, certificado a menos de 10 días, disco por debajo del 8 % |
| ⚠️ **AVISO** | `⚠️ AVISO · Certificado de la sede electrónica` — *Caduca el 21/01/2027 (faltan 25 días) · FNMT-RCM* | Hay que actuar pronto: certificado a menos de 30 días, parches atrasados, cuentas inactivas, web lenta, DMARC en p=none |
| ❔ **SIN DATOS** | `❔ SIN DATOS · Seguridad del correo` — *No se pudo consultar el DNS público* | No se pudo comprobar (se trata como un aviso) |
| ✅ **RECUPERADO** | `✅ RECUPERADO · DC02 · Directorio Activo (LDAP)` — *Duración de la incidencia: 23 min* | Vuelve a la normalidad; llega a los mismos canales que recibieron la alerta |
| 🔁 **SIGUE…** | `🔴 SIGUE CRÍTICO · FS01 · Carpetas compartidas` — *Desde: 14/01 08:15 (hace 4 h)* | Recordatorio mientras no se arregle: cada 4 h los críticos y cada 24 h los avisos |
| 📋 **Resumen diario** | `📋 Resumen diario Vigía · 15/01/2027` — *2 con incidencias · 18 correctas…* | Todos los días a las 8:00, aunque todo esté bien (así sabes que Vigía sigue vivo) |
| 🧪 **Prueba** | `🧪 Prueba de Vigía` | Cuando pulsas «Enviar prueba» en la página de Notificaciones |

### Lo que Vigía hace para que no te ahoguen los avisos
- **Confirmación de fallos:** en red y web, alerta tras **2 fallos seguidos** (`failures_before_alert`). Un corte de un segundo no te despierta.
- **Avisa por cambios, no por cada comprobación:** un servidor caído genera **una** alerta, recordatorios espaciados y una recuperación, no un mensaje cada 2 minutos.
- **Horas de silencio** (22:00–07:30 por defecto): de noche solo llegan los **críticos**. Los avisos se guardan y se envían al terminar el silencio.
- **Enrutado por gravedad:** cada canal recibe solo lo que le corresponde (`min_severity`).
- **Registro:** todo lo enviado (y los fallos de envío) queda en **Notificaciones**, como evidencia para el ENS.

## 2. Reparto recomendado de canales

| Canal | Recibe | Resumen diario | Para qué |
|---|---|---|---|
| 📱 **ntfy** (app en el móvil) | Solo **críticos** | No | Te enteras al momento de lo grave, también de noche |
| 💬 **Telegram** | Avisos y críticos | Sí | Seguimiento en horario laboral, con historial cómodo |
| 📧 **Correo** a `informatica@` | Avisos y críticos | Sí | Constancia formal y archivo |
| 👥 **Teams** (canal de Informática) | Solo críticos | No | Si en el futuro hay más personas en TIC o un responsable de guardia |

> ⚠️ **Disponibilidad fuera de horario:** recibir críticos de noche en el móvil es una **decisión organizativa**. Acuérdalo con Alcaldía y RRHH (guardias, compensación). Si no hay acuerdo, pon `"allow_crit": false` en `quiet_hours` y desactiva ntfy fuera de horario.

## 3. Configurar cada canal

### 📱 ntfy (avisos push al móvil, gratuito, sin registro)
1. Instala **ntfy** en el móvil (Google Play / F-Droid / App Store).
2. Inventa un **tema difícil de adivinar**, por ejemplo `vigia-lazubia-7Hq2Xc9pLm` (quien conozca el nombre puede leerlo: trátalo como una contraseña).
3. En la app: **+ → Suscribirse al tema** → ese nombre.
4. En `config.json`:
   ```json
   { "type": "ntfy", "name": "Móvil", "url": "https://ntfy.sh/vigia-lazubia-7Hq2Xc9pLm", "min_severity": "crit", "summary": false }
   ```
5. En la app, dentro del tema, activa la **prioridad máxima**: los críticos se envían con prioridad 5 y pueden sonar aunque el móvil esté en «No molestar» si lo permites.

**Más privacidad (recomendado a medio plazo):** instala tu propio servidor ntfy en la misma VM (`apt install ntfy` o Docker) con usuarios y token, y usa `"url": "https://vigia.aytolazubia.local:8443/vigia"` con `"token": "tk_…"`. Así los mensajes no pasan por un servicio externo.

> ℹ️ **Datos en los mensajes:** los avisos contienen nombres de servidores y de cuentas, nunca datos de ciudadanos. Aun así, por ENS y RGPD, prioriza los canales corporativos (correo y Teams) o el ntfy propio.

### 💬 Telegram
1. En Telegram, abre **@BotFather** → `/newbot` → ponle nombre (p. ej., *Vigía Ayto*) → copia el **token**.
2. Abre una conversación con tu bot y escribe cualquier cosa.
3. En el navegador: `https://api.telegram.org/bot<TOKEN>/getUpdates` → busca `"chat":{"id":123456789` → ese es tu **chat_id**. Para un grupo, añade el bot al grupo; el id del grupo empieza por `-`.
4. En `config.json`:
   ```json
   { "type": "telegram", "name": "Telegram", "bot_token": "123456:ABC…", "chat_id": "123456789", "min_severity": "warn", "summary": true }
   ```

### 📧 Correo
- **Relé interno** (Exchange local o relé del Ayuntamiento):
  ```json
  { "type": "email", "smtp_host": "smtp.aytolazubia.local", "smtp_port": 25, "starttls": false,
    "from": "vigia@ayto-lazubia.es", "to": ["informatica@ayto-lazubia.es"], "min_severity": "warn" }
  ```
- **Microsoft 365:** crea un **conector de entrada** que autorice la IP pública del Ayuntamiento (relé SMTP al MX `dominio-es.mail.protection.outlook.com`, puerto 25) o usa un buzón con SMTP AUTH si tu tenant aún lo permite. Revisa la documentación vigente de Microsoft.
- Añade el origen al **SPF** si envías hacia fuera.

### 👥 Microsoft Teams
1. En el canal de Teams: **… → Flujos de trabajo** → plantilla **«Publicar en un canal cuando se reciba una solicitud de webhook»** → copia la URL.
2. En `config.json`:
   ```json
   { "type": "webhook", "name": "Teams", "format": "teams", "url": "https://…", "min_severity": "crit", "summary": false }
   ```
   (Los antiguos «conectores de webhook entrante» de Office 365 están retirados; usa Flujos de trabajo.)

### 🔌 Otros
- `"format": "slack"` para Slack o Mattermost.
- `"format": "generic"`: JSON `{title, body, severity, url, ts}` para integrarlo con lo que quieras (por ejemplo, n8n o GLPI).

## 4. Probar
```bash
python3 -m vigia test-notify --config /etc/vigia/config.json
```
O desde el panel: **Notificaciones → 🧪 Enviar prueba a todos los canales**. La tabla de la misma página muestra si cada envío funcionó y el error si falló.

## 5. Ajustes finos (`notifications` en `config.json`)

| Clave | Defecto | Efecto |
|---|---|---|
| `quiet_hours.start` / `end` | `22:00` / `07:30` | Franja de silencio (puede cruzar la medianoche). Vacío = sin silencio |
| `quiet_hours.allow_crit` | `true` | En silencio, ¿se envían los críticos? |
| `weekend_quiet` | `false` | Silencio todo el fin de semana (los críticos siguen la regla anterior) |
| `reminder_hours_crit` / `_warn` | `4` / `24` | Recordatorios mientras siga el problema (0 = nunca) |
| `daily_summary` | `08:00` | Hora del resumen diario (vacío = sin resumen) |
| `notify_recovery` | `true` | Avisar cuando se resuelve |

