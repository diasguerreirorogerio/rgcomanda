#!/usr/bin/env bash
# Backup diário do RG Comanda: banco (pg_dump) e fotos enviadas.
# Retenção: 14 dias. Uso (na pasta do projeto):  scripts/backup.sh
# Agendar no cron às 3h:  0 3 * * * cd /opt/rgcomanda && scripts/backup.sh >> /var/log/rgcomanda-backup.log 2>&1
set -euo pipefail

cd "$(dirname "$0")/.."
DESTINO="${BACKUP_DIR:-/var/backups/rgcomanda}"
RETENCAO_DIAS="${BACKUP_RETENCAO_DIAS:-14}"
QUANDO="$(date -u +%Y%m%d-%H%M%S)"
# Usa os arquivos do COMPOSE_FILE do .env (produção) ou o docker-compose.yml.
COMPOSE=(docker compose)

mkdir -p "$DESTINO"
chmod 700 "$DESTINO"

echo "[$(date -Is)] backup do banco"
"${COMPOSE[@]}" exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner' \
  > "$DESTINO/banco-$QUANDO.dump.tmp"
mv "$DESTINO/banco-$QUANDO.dump.tmp" "$DESTINO/banco-$QUANDO.dump"

echo "[$(date -Is)] backup das fotos"
"${COMPOSE[@]}" exec -T api tar -C /data -czf - uploads > "$DESTINO/fotos-$QUANDO.tar.gz.tmp"
mv "$DESTINO/fotos-$QUANDO.tar.gz.tmp" "$DESTINO/fotos-$QUANDO.tar.gz"

echo "[$(date -Is)] removendo backups com mais de $RETENCAO_DIAS dias"
find "$DESTINO" -maxdepth 1 -type f \( -name 'banco-*.dump' -o -name 'fotos-*.tar.gz' \) \
  -mtime +"$((RETENCAO_DIAS - 1))" -delete

ls -lh "$DESTINO" | tail -n 4
echo "[$(date -Is)] ok"
