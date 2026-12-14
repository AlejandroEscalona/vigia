#!/bin/bash
# Instalación de Vigía en Debian 12/13 o Ubuntu LTS (ejecutar como root).
# Uso:  sudo bash despliegue/instalar-debian.sh
set -euo pipefail

ORIGEN="$(cd "$(dirname "$0")/.." && pwd)"

echo "1/6 Paquetes"
apt-get update -qq
apt-get install -y -qq python3 iputils-ping ca-certificates >/dev/null

echo "2/6 Usuario de servicio 'vigia' (sin shell ni contraseña)"
id vigia >/dev/null 2>&1 || useradd --system --home /var/lib/vigia --shell /usr/sbin/nologin vigia

echo "3/6 Ficheros en /opt/vigia, datos en /var/lib/vigia y configuración en /etc/vigia"
mkdir -p /opt/vigia /var/lib/vigia /etc/vigia
cp -r "$ORIGEN/vigia" /opt/vigia/
chown -R root:root /opt/vigia
chown -R vigia:vigia /var/lib/vigia
chmod 750 /var/lib/vigia

if [ ! -f /etc/vigia/config.json ]; then
  cp "$ORIGEN/config.example.json" /etc/vigia/config.json
  echo "   → Creado /etc/vigia/config.json a partir del ejemplo: EDÍTALO antes de arrancar."
fi
chown root:vigia /etc/vigia/config.json
chmod 640 /etc/vigia/config.json   # contiene tokens: solo root y el servicio pueden leerlo

echo "4/6 Zona horaria (para horas de silencio y resumen diario)"
timedatectl set-timezone Europe/Madrid || true

echo "5/6 Servicio systemd"
cp "$ORIGEN/despliegue/vigia.service" /etc/systemd/system/vigia.service
systemctl daemon-reload
systemctl enable vigia >/dev/null

echo "6/6 Comprobación de la configuración"
cd /opt/vigia
if runuser -u vigia -- python3 -m vigia check --config /etc/vigia/config.json; then
  systemctl restart vigia
  sleep 2
  systemctl --no-pager status vigia | head -5
  echo
  echo "✅ Vigía instalado. Panel: revisa web.public_url en /etc/vigia/config.json"
  echo "   Registros:  journalctl -u vigia -f"
else
  echo "⚠️  Revisa /etc/vigia/config.json y vuelve a ejecutar:  systemctl restart vigia"
fi


