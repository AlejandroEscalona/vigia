# 📍 Dónde y cómo instalar Vigía, paso a paso

> Guía práctica para decidir **dónde** instalar Vigía en el Ayuntamiento y hacerlo **sin experiencia previa**. Tiempo total: unas 2–3 horas la primera vez.

## 1. Lo primero: averigua qué hay en el CPD (semana 1 de enero)

«El servidor del Ayuntamiento» suele ser **una o varias máquinas físicas** en un armario (rack). Puede que dentro tengan **varios servidores virtuales**. Vigía no se instala dentro del Windows que comparte carpetas o hace de controlador de dominio: se instala en **su propia máquina virtual pequeña**, como un servidor más.

### Cómo saber si hay virtualización (5 minutos)

| Pregunta / prueba | Si la respuesta es… | Significa |
|---|---|---|
| ¿Al conectar una pantalla al servidor físico aparece una pantalla amarilla y gris con «VMware ESXi»? | Sí | **VMware ESXi**. Se gestiona desde el navegador: `https://IP-DEL-SERVIDOR` |
| En un Windows Server, ¿existe el «Administrador de Hyper-V» (menú Inicio) y muestra máquinas virtuales? | Sí | **Hyper-V** |
| ¿Responde `https://IP-DEL-SERVIDOR:8006` con una pantalla de inicio de sesión de «Proxmox»? | Sí | **Proxmox VE** |
| En tu inventario de AD, ¿hay servidores con modelo «Virtual Machine» o «VMware Virtual Platform»? `Get-CimInstance -ComputerName SERVIDOR Win32_ComputerSystem \| Select Model` | Sí | Esos servidores son **virtuales**: hay un hipervisor en algún sitio |
| Pregunta al proveedor de mantenimiento o a la Diputación | «Tenéis un ESXi / Hyper-V con X servidores» | Ellos te dirán dónde está y cómo entrar |

### Comprueba que hay sitio
En la consola del hipervisor, mira la **RAM libre** (Vigía necesita **1 GB**) y el **espacio en disco libre** (**16 GB**). Casi cualquier servidor de virtualización lo tiene.

> ⚠️ **Si el hipervisor lo gestiona un proveedor externo**, coordínalo con él antes (es un cambio en su plataforma). Y apúntalo en el inventario y en tu bitácora: es un servidor nuevo (lo pide el ENS).

### Decide

```
¿Hay virtualización (ESXi, Hyper-V, Proxmox) con 1 GB de RAM y 16 GB libres?
 ├─ SÍ → Opción A: máquina virtual (⭐ recomendada)
 └─ NO → ¿Hay un NAS Synology o QNAP moderno con Docker?
          ├─ SÍ → Opción B: contenedor en el NAS
          └─ NO → Opción C: mini PC dedicado (contrato menor de ~200 €)
```

## 2. Opción A · Máquina virtual (⭐ recomendada)

Primero descarga el instalador de **Debian 12** («netinst», unos 600 MB) desde **debian.org** en tu PC del Ayuntamiento y súbelo al hipervisor.

### A1 · Si es VMware ESXi (desde el navegador)
1. Entra en `https://IP-DEL-ESXI` con el usuario `root` (o el que te dé el proveedor).
2. **Almacenamiento → Explorador de almacén de datos → Cargar** → sube la ISO de Debian.
3. **Máquinas virtuales → Crear/registrar máquina virtual**:
   - Nombre: `VIGIA` · SO invitado: **Linux · Debian GNU/Linux 12 (64 bits)**.
   - **1 CPU · 1 GB de RAM · disco de 16 GB** (aprovisionamiento fino).
   - Adaptador de red: el **grupo de puertos de la red de servidores**.
   - Unidad de CD/DVD: **Archivo ISO del almacén de datos** → la ISO de Debian, marcando «Conectar al encender».
4. Enciéndela y abre la **consola** → instala Debian (apartado 5).
5. **Arranque automático:** Host → Administrar → Sistema → **Inicio automático** → Habilitar → en la VM: «Iniciar automáticamente».

### A2 · Si es Hyper-V (PowerShell como administrador en el servidor Hyper-V)
```powershell
Get-VMSwitch                     # anota el nombre del conmutador virtual de la red de servidores
New-VM -Name "VIGIA" -Generation 2 -MemoryStartupBytes 1GB `
  -NewVHDPath "D:\Hyper-V\VIGIA\vigia.vhdx" -NewVHDSizeBytes 16GB -SwitchName "NOMBRE_DEL_CONMUTADOR"
Set-VMMemory -VMName VIGIA -DynamicMemoryEnabled $false
Set-VMFirmware -VMName VIGIA -SecureBootTemplate MicrosoftUEFICertificateAuthority   # necesario para Linux
Add-VMDvdDrive -VMName VIGIA -Path "D:\ISO\debian-12-amd64-netinst.iso"
Set-VMFirmware -VMName VIGIA -FirstBootDevice (Get-VMDvdDrive -VMName VIGIA)
Set-VM -Name VIGIA -AutomaticStartAction Start -AutomaticStartDelay 120 -AutomaticStopAction ShutDown
# Si la red de servidores es una VLAN etiquetada (pregunta o mira la de otros servidores):
# Set-VMNetworkAdapterVlan -VMName VIGIA -Access -VlanId 20
Start-VM VIGIA
vmconnect localhost VIGIA        # abre la consola para instalar Debian
```
(Cambia `D:\Hyper-V` y `D:\ISO` por las carpetas reales del servidor.)

### A3 · Si es Proxmox (desde el navegador)
1. Entra en `https://IP-DEL-PROXMOX:8006`.
2. **local → ISO Images → Upload** → la ISO de Debian.
3. **Create VM**: nombre `vigia` · ISO de Debian · disco de 16 GB · 1 núcleo · 1024 MB · red `vmbr0` (con *VLAN Tag* si se usa).
4. En la VM: **Options → Start at boot → Yes**.
5. **Console** → instala Debian (apartado 5).

## 3. Opción B · Contenedor en un NAS Synology o QNAP
1. Instala **Container Manager** (Synology) o **Container Station** (QNAP) desde el centro de paquetes.
2. Copia la carpeta de Vigía al NAS (por ejemplo, `/docker/vigia`) y crea allí tu `config.json` (genéralo con el asistente en tu PC, apartado 6).
3. En `config.json` pon `"data_dir": "/var/lib/vigia"` y `"web": {"host": "0.0.0.0", …}`.
4. Container Manager → **Proyecto → Crear** → ruta `/docker/vigia` → usa el `docker-compose.yml` incluido → Construir e iniciar.
5. Comprueba que el proyecto está marcado para **reiniciarse automáticamente**.

> ⚠️ Si el NAS es también el destino de las copias, un fallo del NAS se lleva las dos cosas. Por eso el latido externo (healthchecks.io) es imprescindible en esta opción.

## 4. Opción C · Mini PC dedicado
1. **Qué comprar** (contrato menor, unos 150–250 €): mini PC con Intel N100 o similar, **8 GB de RAM y SSD de 256 GB**, con puerto de red Ethernet. Inventaríalo con su etiqueta.
2. Crea un **USB de instalación de Debian** (con Rufus o con el Ventoy de tu maletín).
3. En la BIOS del mini PC activa **«Restore on AC Power Loss → Power On»**: así se enciende solo cuando vuelve la luz. Es imprescindible.
4. Instala Debian (apartado 5), conéctalo por cable a la red de servidores y **enchúfalo al SAI** del CPD.

## 5. Instalar Debian (igual en todas las opciones, unos 20 minutos)

Al arrancar desde la ISO, elige **«Install»** (no «Graphical install», aunque ambos sirven) y responde:

| Pantalla | Qué poner |
|---|---|
| Idioma, país y teclado | Español · España · Español |
| Nombre de la máquina | `vigia` |
| Dominio | `aytolazubia.local` (el dominio real) |
| Contraseña de root | Una larga, **guardada en el gestor de contraseñas** |
| Usuario | Tu nombre (por ejemplo, `tecnico`) y su contraseña |
| Red | Si no hay DHCP en esa red o quieres fijarla ya: «Configurar la red manualmente» → **IP fija** (p. ej., 10.10.20.40), máscara, puerta de enlace y **DNS = los controladores de dominio** |
| Particionado | «Guiado: utilizar todo el disco» → todo en una partición |
| Selección de programas | **Desmarca** «Entorno de escritorio» y GNOME. **Marca** «Servidor SSH» y «Utilidades estándar del sistema» |
| GRUB | Sí, en el disco principal |

Al terminar, reinicia (quita la ISO si te lo pide) e inicia sesión. Luego:
```bash
su -                       # pasar a root (pide la contraseña de root)
apt update && apt upgrade -y
apt install -y unzip curl
# Solo según el hipervisor:
apt install -y open-vm-tools          # si es VMware ESXi
apt install -y qemu-guest-agent       # si es Proxmox
ip a                                  # comprueba la IP de la máquina
```

Desde tu PC con Windows ya puedes conectarte por SSH (PowerShell): `ssh tecnico@10.10.20.40` y después `su -`.

> Pide que añadan el registro **`vigia` → 10.10.20.40** en el DNS del dominio (o hazlo tú en `dnsmgmt.msc`). Así abrirás el panel con un nombre en lugar de con la IP.

## 6. Llevar Vigía a la máquina y arrancarlo

El repositorio es **privado**, así que no basta con un `git clone` normal. La forma más sencilla:

1. **En tu PC:** entra en **github.com** con tu cuenta → repositorio `vigia` → botón verde **Code → Download ZIP**.
2. Copia el ZIP a la VM con **WinSCP** (gratuito: protocolo SFTP, la IP de la VM y tu usuario) o desde PowerShell:
   `scp .\vigia-main.zip tecnico@10.10.20.40:/home/tecnico/`
3. **En la VM, como root:**
   ```bash
   cd /home/tecnico && unzip vigia-main.zip && cd vigia-main
   bash despliegue/instalar-debian.sh                            # instala el servicio (su prueba inicial fallará: es normal, aún usa el ejemplo)
   cd /opt/vigia && python3 -m vigia setup --config /etc/vigia/config.json   # asistente: a «¿Sobrescribirlo?» responde s
   chown root:vigia /etc/vigia/config.json && chmod 640 /etc/vigia/config.json
   runuser -u vigia -- python3 -m vigia check --config /etc/vigia/config.json   # prueba
   python3 -m vigia test-notify --config /etc/vigia/config.json                # te llega una prueba al móvil
   systemctl restart vigia && systemctl status vigia --no-pager
   ```
4. Abre en tu PC **http://vigia.aytolazubia.local:8088** (o la IP) → usuario `admin` y la contraseña que pusiste en el asistente.

**Alternativa con `git`** (más cómoda para actualizar): en GitHub crea un *Personal access token* de tipo **fine-grained**, de **solo lectura** y **solo para el repositorio vigia**. Después: `git clone https://AlejandroEscalona@github.com/AlejandroEscalona/vigia.git` y, como contraseña, pega el token.

### Actualizar en el futuro
Descarga el ZIP nuevo (o haz `git pull`), y después:
```bash
cp -r vigia /opt/vigia/ && systemctl restart vigia
```
La configuración y el histórico no se tocan: están en `/etc/vigia` y `/var/lib/vigia`.

## 7. Comprobación final (checklist)
- [ ] La VM (o el mini PC) **arranca sola** al encender el servidor o al volver la luz.
- [ ] Tiene **IP fija** y nombre en el DNS.
- [ ] `systemctl status vigia` dice **active (running)**.
- [ ] El panel abre desde tu PC y pide contraseña.
- [ ] Ha llegado la **notificación de prueba** al móvil.
- [ ] El **latido externo** (healthchecks.io) está configurado.
- [ ] La VM está incluida en las **copias de seguridad**.
- [ ] Está apuntada en el **inventario** (GLPI) y en la bitácora: «Alta del servidor VIGIA, IP …, función: monitorización».

## 8. Sobre el código y el Ayuntamiento
Vigía está en tu repositorio personal. Para que el Ayuntamiento no dependa de tu cuenta:
- Guarda una **copia del ZIP de la versión instalada** en la carpeta de documentación TIC (`TIC/03_Sistemas/Vigia/`).
- Documenta la instalación en su ficha de sistema (IP, ubicación, contraseñas en el gestor).
- Más adelante puedes publicarlo con licencia libre (EUPL) o moverlo a una cuenta institucional, para que otro técnico pueda mantenerlo si un día no estás.


