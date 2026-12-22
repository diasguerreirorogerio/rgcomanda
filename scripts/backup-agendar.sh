#!/usr/bin/env bash
# Agenda o backup diário (scripts/backup.sh) no cron do sistema.
# Uso (na VPS, na pasta do projeto):  sudo scripts/backup-agendar.sh [HORA]
# HORA padrão: 3 (3h da manhã, no fuso da VPS). Rodar de novo só troca a hora.
set -euo pipefail

cd "$(dirname "$0")/.."
PASTA="$(pwd)"
HORA="${1:-3}"
ARQUIVO="${CRON_ARQUIVO:-/etc/cron.d/rgcomanda-backup}"
LOG="${BACKUP_LOG:-/var/log/rgcomanda-backup.log}"

if ! [[ "$HORA" =~ ^([0-9]|1[0-9]|2[0-3])$ ]]; then
  echo "Hora inválida: $HORA (use 0 a 23)" >&2
  exit 1
fi

cat > "$ARQUIVO" << EOF
# Backup diário do RG Comanda (criado por scripts/backup-agendar.sh)
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
0 $HORA * * * root cd $PASTA && scripts/backup.sh >> $LOG 2>&1
EOF
chmod 644 "$ARQUIVO"
echo "Backup agendado todo dia às ${HORA}h em $ARQUIVO (log em $LOG)."
if grep -qE '^BACKUP_RCLONE_DESTINO=.+' .env 2> /dev/null; then
  echo "Cópia para fora da VPS: ligada (BACKUP_RCLONE_DESTINO)."
else
  echo "AVISO: sem BACKUP_RCLONE_DESTINO no .env, o backup fica só nesta VPS."
fi
