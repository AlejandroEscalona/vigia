# 🛡️ Vigía

**Panel de salud, seguridad y cumplimiento** para el técnico informático del Ayuntamiento: comprueba cada pocos minutos que todo funciona, **avisa al móvil cuando algo falla** y genera el **informe trimestral**.

- **Sin dependencias:** solo Python 3.9 o superior. Funciona en Debian, Windows, macOS o Docker.
- **Ligero:** una VM de 1 GB de RAM. Usa SQLite como base de datos.
- **Probado** con Python 3.9 y 3.15.

## Qué vigila

| Área | Cómo | Ejemplos |
|---|---|---|
| 🖥️ Servidores y red | `ping`, `tcp` | Controladores de dominio (LDAP/DNS), ficheros (SMB), firewall, enlaces de sedes, salida a Internet |
| 🌐 Servicios al ciudadano | `http` (código, texto esperado, tiempo de respuesta) | Sede electrónica, web municipal, GLPI |
| 🔐 Certificados | `tls` (caducidad y confianza) | Sede, web, paneles internos (aviso a 30 días, crítico a 10) |
| 📧 Correo | `dns_mail` | SPF, DMARC, MX y cambios no autorizados del SPF |
| 💾 Copias de seguridad | `push` (latidos), recolector, `file_age` | Veeam, restic, robocopy, rotación del disco desconectado |
| 🪟 Directorio Activo y servidores (recolector) | PowerShell, solo lectura | Cuentas inactivas, bloqueadas y con contraseña sin caducidad, Admins. del dominio, Windows sin soporte, krbtgt, parches, discos, servicios detenidos, certificados de servidores |
| 💽 Disco | `disk` | Disco de Vigía o del NAS montado |

## Pruébalo ahora (modo demo)

```bash
cd ~/Developer/vigia
python3 -m vigia demo
```
Abre **http://127.0.0.1:8088** · usuario `admin` · contraseña `vigia-demo`.

La demo combina comprobaciones reales (boe.es, gmail.com, 8.8.8.8, tu disco) con datos de ejemplo de un ayuntamiento: recolector, copias y 30 días de histórico. Las notificaciones salen por la terminal.

Simula que una copia ha terminado bien y mira cómo cambia el panel:
```bash
curl "http://127.0.0.1:8088/api/push/demo-nas?status=ok&msg=Copia%20manual"
```

## Páginas del panel

| Página | Contenido |
|---|---|
| **Panel** | Semáforo general, grupos ordenados por gravedad, disponibilidad a 7 días e histórico reciente |
| **Detalle** | Disponibilidad a 24 h, 7, 30 y 90 días, línea de tiempo, historial, botón «Comprobar ahora» e instrucciones de latido |
| **Recolector** | Último informe: servidores, copias, certificados y todos los hallazgos del Directorio Activo |
| **Notificaciones** | Canales, prueba de envío, resumen bajo demanda y registro de todo lo enviado |
| **Informe trimestral** | KPIs, tabla por comprobación y **texto listo para el informe a Alcaldía y al Comité ENS**. Imprimible a PDF |
| **Ayuda** | URLs de latidos, recolector y API |

## Documentación
- 🌱 [**Vigía explicado desde cero**](docs/GUIA_DESDE_CERO.md): qué es, cómo funciona, uso diario, **8 ejercicios con la demo** y puesta en marcha por fases. **Empieza por aquí.**
- 📍 [**Dónde y cómo instalarlo, paso a paso**](docs/DONDE_Y_COMO_INSTALAR.md): averiguar qué hay en el CPD, crear la máquina virtual (ESXi, Hyper-V, Proxmox), NAS o mini PC, instalar Debian y llevar Vigía desde GitHub.
- 📦 [**Implantarlo en el Ayuntamiento**](docs/DESPLIEGUE.md): VM, instalación, HTTPS, cortafuegos, recolector, latidos y encaje con el ENS.
- 🔔 [**Notificaciones**](docs/NOTIFICACIONES.md): qué avisos recibirás y cómo configurar ntfy, Telegram, correo y Teams.

## Órdenes
```bash
python3 -m vigia setup --config config.json        # asistente: crea la configuración con preguntas
python3 -m vigia run --config config.json          # servicio
python3 -m vigia check --config config.json        # probar todas las comprobaciones una vez
python3 -m vigia test-notify --config config.json  # probar los canales
python3 -m vigia hash-password                     # contraseña del panel
python3 -m vigia token                             # token aleatorio
python3 -m unittest discover -s tests              # tests
```

## Estructura
```
vigia/          programa (Python, biblioteca estándar)
agente/         recolector PowerShell, registro de la tarea y script de latido
ejemplos/       copia restic con latido
despliegue/     instalador para Debian y servicio systemd
docs/           implantación y notificaciones
tests/          tests automáticos
config.example.json · Dockerfile · docker-compose.yml
```

## API
| Método | Ruta | Autenticación | Uso |
|---|---|---|---|
| GET | `/health` | — | Comprobar que Vigía está vivo |
| GET/POST | `/api/push/<token>?status=ok\|fail&msg=…` | Token en la URL | Latidos de tareas |
| POST | `/api/agent/<id>` | `Authorization: Bearer <agent_token>` | Informe del recolector |
| GET | `/api/status` | Usuario y contraseña | Estado en JSON (p. ej., para la app TIC Toolkit) |



