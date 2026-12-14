#!/bin/bash
# Copia de seguridad con restic + latido a Vigía.
# Programar con cron (crontab -e):   30 2 * * *  /opt/scripts/copia-restic.sh
set -u
VIGIA="https://vigia.aytolazubia.local:8088/api/push/CAMBIA-ESTE-TOKEN"
export RESTIC_REPOSITORY=/mnt/nas_copias/restic-ficheros
export RESTIC_PASSWORD_FILE=/root/.restic_pass
LOG=/var/log/copia-restic.log

{
  echo "=== $(date '+%F %T') inicio"
  restic backup /srv/datos --tag diario --exclude-caches &&
  restic forget --keep-daily 14 --keep-weekly 8 --keep-monthly 12 --prune &&
  restic check --read-data-subset=2%
} >>"$LOG" 2>&1
RC=$?

if [ $RC -eq 0 ]; then
  RESUMEN=$(restic stats --mode raw-data 2>/dev/null | awk '/Total Size/ {print $3" "$4}')
  curl -fsS -m 15 --get "$VIGIA" --data-urlencode "status=ok" --data-urlencode "msg=restic correcto · repositorio ${RESUMEN}" >/dev/null
else
  curl -fsS -m 15 --get "$VIGIA" --data-urlencode "status=fail" --data-urlencode "msg=restic falló (código $RC), ver $LOG" >/dev/null
fi
exit $RC

