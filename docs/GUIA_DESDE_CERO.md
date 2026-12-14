# 🛡️ Vigía explicado desde cero

> Guía para quien **nunca ha montado un sistema de monitorización**. Primero entenderás qué es y cómo funciona, después practicarás con la demo en tu ordenador y, al final, verás cómo se pone en marcha en el Ayuntamiento, paso a paso y sin prisas.

## 1. ¿Qué es Vigía? (en una frase)

**Un vigilante de seguridad informático** que hace rondas cada pocos minutos por los sistemas del Ayuntamiento y **te avisa al móvil si algo va mal**, antes de que te llame alguien para decírtelo.

### La analogía del vigilante

| Vigilante de un edificio | Vigía |
|---|---|
| Hace rondas cada cierto tiempo | Cada comprobación se repite cada X minutos |
| Prueba que las puertas estén cerradas | Prueba que los servidores, la sede y la web **respondan** |
| Apunta todo en su libreta | Guarda cada resultado en su **base de datos** (histórico) |
| Te llama si hay un problema | Te manda un **aviso** (Telegram, móvil, correo) |
| No te llama cada ronda si todo va bien | Solo avisa cuando **algo cambia**, y un resumen cada mañana |
| Al final del mes entrega un parte | **Informe trimestral** con disponibilidad e incidencias |

## 2. Las tres formas en que Vigía se entera de las cosas

### A) Vigía pregunta: «¿Estás ahí?»
Él mismo se conecta a cada cosa y comprueba que contesta:

| Tipo | Qué hace | Ejemplo |
|---|---|---|
| **ping** | Toca a la puerta de un equipo: ¿responde? | Router de la Policía Local |
| **tcp** (puerto) | Comprueba que un **servicio** concreto atiende. Un servidor puede estar encendido pero con el servicio caído | DC01 puerto 389 (Directorio Activo), FS01 puerto 445 (carpetas) |
| **http** | Abre una web como lo haría un navegador | Sede electrónica |
| **tls** | Mira la **fecha de caducidad** del certificado de una web | Certificado de la sede |
| **dns_mail** | Revisa la configuración antisuplantación del correo | `ayto-lazubia.es` |

> 💡 **¿Qué es un puerto?** Un servidor es como un edificio con muchas puertas numeradas; cada servicio atiende en la suya. El Directorio Activo en la 389, las carpetas compartidas en la 445, la web en la 443… Vigía llama a la puerta concreta del servicio que te importa.

### B) Le avisan: los «latidos»
Hay cosas que Vigía no puede preguntar, como «¿se hizo la copia de esta noche?». Por eso es **la tarea la que avisa a Vigía al terminar**, visitando una dirección web secreta (con un **token**, que funciona como una contraseña larga dentro de la dirección).

- Si el aviso llega → ✅ todo bien.
- Si llega diciendo «fallo» → 🔴 crítico.
- **Si no llega a tiempo** → 🔴 crítico. Esta es la clave: detecta las copias que fallan **en silencio** (porque el servidor estaba apagado, porque el disco estaba lleno…), que es el fallo más peligroso.

### C) Un informador: el recolector
Hay información que **solo se ve desde dentro de Windows**: cuentas del Directorio Activo, parches instalados, espacio en disco de los servidores… Para eso está el **recolector**, un script de PowerShell que se ejecuta **cada hora** en un servidor del dominio, **solo lee** y le pasa a Vigía un «parte» con todo lo que ve.

```
             ┌─────────────────────────────┐
  pregunta → │                             │ → 📱 avisos
  latidos  → │   VIGÍA (un programa en     │ → 🖥️ panel web
  parte    → │   una máquina pequeña)      │ → 📄 informe trimestral
             └─────────────────────────────┘
```

## 3. Mini-glosario (lo justo)

| Palabra | Qué significa aquí |
|---|---|
| **Máquina virtual (VM)** | Un «ordenador dentro de otro». En el servidor físico del Ayuntamiento (el hipervisor) se crea uno pequeño solo para Vigía |
| **Debian** | Versión gratuita de Linux, muy estable, ideal para servicios como este |
| **IP** | La «dirección postal» de un equipo en la red (p. ej., 10.10.20.10) |
| **Servicio (systemd)** | Programa que arranca solo al encender la máquina y se reinicia si falla |
| **config.json** | El fichero donde está apuntado qué vigilar y a quién avisar. **No hace falta escribirlo a mano**: lo genera el asistente |
| **Token** | Contraseña larga y aleatoria que identifica una tarea o el recolector |
| **Estados** | ✅ OK · ⚠️ AVISO (hay que actuar pronto) · 🔴 CRÍTICO (actuar ya) · ❔ SIN DATOS (no se pudo comprobar) |

## 4. Cómo se usa en el día a día (5 minutos)

| Cuándo | Qué haces |
|---|---|
| **Cada mañana** | Lees el **resumen de las 8:00** en Telegram o el correo. Si dice «Todo en orden ✅», a otra cosa |
| **Cuando llega un aviso** | 1) Lo lees en el móvil. 2) Abres el panel y entras en la tarjeta: verás **desde cuándo** y el **historial**. 3) Lo arreglas (o escalas). 4) Pulsas «Comprobar ahora». 5) Te llegará **✅ RECUPERADO** con lo que duró |
| **Si un aviso es una falsa alarma** | Ajusta la comprobación: que espere más fallos seguidos (`failures_before_alert`) o súbele el tiempo de espera. Una alarma que siempre se ignora es peor que no tenerla |
| **Cuando montas algo nuevo** | Un servidor, una copia o una web nueva → la añades a Vigía (asistente o `config.json`) |
| **Final de trimestre** | Panel → **Informe trimestral** → «Imprimir / guardar PDF» → al Alcalde y al Comité de Seguridad |

### Qué hacer ante los avisos más típicos

| Aviso | Primer paso |
|---|---|
| 🔴 Copia sin confirmación | ¿Se ejecutó la tarea? Mira la consola de copias (Veeam…) o el log del script. ¿Disco del NAS lleno? |
| 🔴 Servidor o puerto no accesible | Ping al servidor → si responde, el servicio está caído (reinícialo); si no, revisa el servidor o la red |
| ⚠️ Certificado caduca en N días | Gestiona la renovación (con la Diputación o el proveedor si es la sede) |
| 🔴 Disco por debajo del 8 % | Libera espacio o amplía el disco antes de que el servicio se pare |
| ⚠️ Cuentas inactivas o admins de más | Revísalas con RRHH y deshabilita las que sobren |

## 5. Practica con la demo (en tu Mac, sin riesgo)

Arranca la demo (si ya la tienes abierta, no hace falta):
```bash
cd ~/Developer/vigia
python3 -m vigia demo
```
Abre **http://127.0.0.1:8088** (usuario `admin`, contraseña `vigia-demo`). Deja esa terminal abierta: ahí aparecerán los avisos. Para los ejercicios, abre **otra** terminal.

**Ejercicio 1 · Lee el panel (2 min)**
Arriba está el semáforo general. Los grupos con problemas aparecen primero. En cada tarjeta: estado, mensaje, desde cuándo, disponibilidad a 7 días y una barrita con las últimas comprobaciones (verde, ámbar o rojo).

**Ejercicio 2 · Arregla una copia (3 min)**
La tarjeta «Copia nocturna al NAS» está en 🔴. Simula que la copia ha terminado bien:
```bash
curl "http://127.0.0.1:8088/api/push/demo-nas?status=ok&msg=Copia%20correcta"
```
Recarga el panel: pasa a ✅ y en la primera terminal verás el aviso «RECUPERADO».

**Ejercicio 3 · Simula una copia fallida (2 min)**
```bash
curl "http://127.0.0.1:8088/api/push/demo-nas?status=fail&msg=Disco%20lleno"
```
Vuelve a 🔴 y aparece el aviso con el motivo. Así lo verías en Telegram.

**Ejercicio 4 · Mira el parte del recolector (3 min)**
Abre la tarjeta «Equipos con Windows sin soporte» → «Ver informe completo del recolector». Son los hallazgos típicos de un ayuntamiento: cuentas sin usar, administradores de más, servidores 2016…

**Ejercicio 5 · Añade tu propia comprobación (5 min)**
Abre `demo/config.json` con cualquier editor y, dentro de `"checks": [`, añade al principio:
```json
{ "id": "mi-router", "name": "Router de mi casa", "group": "Red", "type": "ping", "host": "192.168.1.1" },
```
Detén la demo (Ctrl+C en su terminal) y vuelve a arrancarla con `python3 -m vigia demo`. Tu router aparece en el grupo «Red».

**Ejercicio 6 · Recibe los avisos en tu móvil (10 min)**
1. En Telegram busca **@BotFather** → `/newbot` → ponle nombre → copia el **token**.
2. Escribe «hola» a tu bot y abre `https://api.telegram.org/bot<TOKEN>/getUpdates`. Copia el número de `"chat":{"id": …}`.
3. En `demo/config.json`, en `"channels"`, añade (separado por una coma del canal de consola):
   ```json
   { "type": "telegram", "name": "Mi Telegram", "bot_token": "TU_TOKEN", "chat_id": "TU_CHAT_ID", "min_severity": "warn" }
   ```
4. Reinicia la demo → **Notificaciones → 🧪 Enviar prueba**. Te llega al móvil. Repite el ejercicio 3 y verás el aviso real.

**Ejercicio 7 · El informe trimestral (2 min)**
Panel → **Informe trimestral** → «Imprimir / guardar PDF». Fíjate en el apartado «Texto sugerido»: es lo que pegarías en tu informe para Alcaldía.

**Ejercicio 8 · El asistente de configuración (5 min)**
```bash
python3 -m vigia setup --config prueba.json
python3 -m vigia check --config prueba.json
```
Responde a las preguntas: así crearás la configuración real del Ayuntamiento cuando llegue el momento.

> 🔄 Para empezar la demo desde cero: `rm -rf demo` y vuelve a arrancarla.

## 6. Ponerlo en marcha en el Ayuntamiento (sin prisa y por fases)

### ¿Dónde se instala? (tiene que estar encendido 24/7)
Un vigilante solo sirve si está despierto: Vigía debe ejecutarse en algo que **nunca se apague**. Gasta muy poco (unos 150 MB de RAM y casi nada de CPU), así que cabe en lo que ya esté siempre encendido. En enero, durante el inventario, mira qué hay y decide con esta tabla:

| Si en el Ayuntamiento hay… | Instálalo en… | Coste | Valoración |
|---|---|---|---|
| **Un servidor de virtualización** (VMware ESXi, Hyper-V, Proxmox) con algo de RAM libre | **Una máquina virtual Debian pequeña** en él | 0 € | ⭐ **La mejor opción**: ya está en el CPD, con SAI y copias |
| Un **NAS moderno** (Synology o QNAP con Docker / Container Manager) | Un **contenedor Docker** en el NAS | 0 € | ✅ Buena. Si el NAS es también el destino de las copias, un fallo del NAS se lleva las dos cosas |
| Solo servidores Windows físicos, sin virtualización | Un **mini PC** dedicado (por ejemplo, Intel N100 con 8 GB y SSD) conectado al SAI | ~150–250 € (contrato menor) · consumo de luz ~10 €/año | ✅ Buena e independiente. Inventaríalo como un servidor más |
| Nada de lo anterior y sin presupuesto | Como tarea programada en un Windows Server que ya exista (no en un controlador de dominio) | 0 € | ⚠️ Solución temporal: los reinicios por parches lo paran |
| ¿La Diputación aloja máquinas virtuales de los municipios? | Pregúntalo en la reunión de febrero | 0 € | Puede ser una opción, pero entonces vigilarías desde fuera de la red municipal |

❌ **Dónde NO instalarlo:**
- **En tu portátil o tu PC:** se apaga, se suspende y se va contigo.
- **En un controlador de dominio:** son servidores críticos (Tier 0) y no se les instala nada extra.
- **En un servidor en la nube externo:** no puede ver la red interna y sacaría datos fuera.

**Detalles para que no se pare nunca:**
- En el hipervisor, marca la máquina virtual para que **arranque automáticamente** al encenderse el servidor.
- El servicio de Vigía ya arranca solo al encender la máquina y se reinicia si falla.
- El equipo donde esté debe estar conectado al **SAI**.

### ¿Quién vigila al vigilante?
Si se cae el servidor donde está Vigía, se va la luz o **se corta Internet en el Ayuntamiento**, Vigía no podrá avisarte. Solución gratuita en 5 minutos:
1. Crea una cuenta gratuita en **https://healthchecks.io** y añade una comprobación: *Period* 5 minutos, *Grace* 10 minutos.
2. Conecta tu Telegram o tu correo en *Integrations*.
3. Copia su URL (`https://hc-ping.com/…`) y pégala en la pregunta ④ del asistente, o en `self_heartbeat.url` de `config.json`.
4. Vigía la llamará cada 5 minutos. **Si deja de llamar, healthchecks.io te avisa** de que Vigía está caído o de que el Ayuntamiento se ha quedado sin Internet.

> Además, el **resumen diario de las 8:00** es otra señal de vida: si un día no llega, algo pasa.

### Por fases
**No lo montes la primera semana.** Primero necesitas conocer la casa (Mes 1 del plan). Lo ideal es **febrero o marzo**, y por fases:

| Fase | Qué vigilas | Cuándo |
|---|---|---|
| **1 · Lo básico** | Controladores de dominio, servidor de ficheros, sede, web, certificados, salida a Internet. Avisos a tu Telegram | Semana 1 tras instalar |
| **2 · Copias** | Latido de cada copia (Veeam, NAS, disco desconectado) | Cuando revises las copias (Política de copias) |
| **3 · Recolector** | Directorio Activo, parches, discos, certificados de servidores | Cuando tengas una cuenta de servicio (gMSA) |
| **4 · Ajuste fino** | Quitar falsas alarmas, sedes remotas, horas de silencio, informe trimestral | Primer trimestre de uso |

### Antes de empezar, reúne esto (checklist)
- [ ] **Dónde crear la máquina virtual:** acceso al hipervisor (VMware, Hyper-V, Proxmox…) o a quien lo gestione (proveedor o Diputación). Si no hay hipervisor, sirve un PC viejo con Debian.
- [ ] Una **IP fija libre** en la red de servidores y, si puedes, un nombre DNS (`vigia.dominio.local`).
- [ ] La **lista de servidores** con su IP (la tendrás del inventario del Mes 1).
- [ ] La **dirección de la sede electrónica y de la web**, y el **dominio del correo**.
- [ ] **Telegram o ntfy** en tu móvil (o un correo al que enviar los avisos).

### Los pasos, explicados
> 📍 **La guía detallada de cada caso** (cómo saber qué hay en el CPD, crear la VM en ESXi, Hyper-V o Proxmox, instalar Debian y llevar Vigía desde GitHub) está en [DONDE_Y_COMO_INSTALAR.md](DONDE_Y_COMO_INSTALAR.md).

> Los comandos se ejecutan como **root** (en la VM: `su -` e introduces la contraseña de root que pusiste al instalar Debian).

1. **Crear la VM** con Debian, 1 CPU, 1 GB de RAM y 16 GB de disco, en la red de servidores y con la IP fija. *(Si nunca lo has hecho: es como instalar Windows en un PC, pero eligiendo «Debian». Puedes pedir ayuda al proveedor del hipervisor la primera vez.)*
2. **Copiar Vigía a la VM** (desde tu PC, con el programa WinSCP o con `git clone`).
3. **Instalar:** `bash despliegue/instalar-debian.sh`. Crea el servicio, que arranca solo cada vez que se enciende la máquina.
4. **Configurar con el asistente:** `cd /opt/vigia && python3 -m vigia setup --config /etc/vigia/config.json`. Responde a las preguntas de la **fase 1** y guarda bien las URLs de latido y el token que te muestra.
5. **Probar:** `runuser -u vigia -- python3 -m vigia check --config /etc/vigia/config.json` y `python3 -m vigia test-notify --config /etc/vigia/config.json`.
6. **Arrancar:** `chown root:vigia /etc/vigia/config.json && systemctl restart vigia` y abre el panel desde tu PC con la dirección que indicaste.
7. **Fases 2 y 3**, cuando toque: sigue las secciones 6 y 7 de [DESPLIEGUE.md](DESPLIEGUE.md).

> 🆘 Si algo no funciona, el registro te dice qué pasa: `journalctl -u vigia -n 50`

## 7. Problemas típicos

| Síntoma | Causa probable | Solución |
|---|---|---|
| El panel no abre desde mi PC | El servicio está parado o el cortafuegos bloquea el puerto | `systemctl status vigia` · revisa el cortafuegos (puerto 8088) |
| No me llegan los avisos | Token o chat_id incorrectos, o la VM sin salida a Internet | Notificaciones → «Enviar prueba» y mira el error en la tabla |
| Me llegan demasiados avisos | Umbrales muy estrictos o equipos que se apagan por la noche | Sube `failures_before_alert`, quita esas comprobaciones o usa las horas de silencio |
| Un servidor aparece caído pero funciona | Su cortafuegos bloquea ping o ese puerto | Usa `tcp` a un puerto que sepas que atiende |
| El recolector no informa | Token, conexión o permisos | Ejecuta el script con `-DryRun -Verbose` en el servidor y revisa `C:\Vigia\recolector.log` |
| «SIN DATOS» en el correo | El firewall bloquea el DNS cifrado y no hay `dig`/`nslookup` | `apt install dnsutils` en la VM |





