#!/usr/bin/env bash
# Restaura um backup feito por scripts/backup.sh. APAGA os dados atuais do banco.
# Uso: scripts/restaurar.sh /var/backups/rgcomanda/banco-AAAAMMDD-HHMMSS.dump [fotos-....tar.gz]
set -euo pipefail

cd "$(dirname "$0")/.."
BANCO="${1:?informe o arquivo banco-*.dump}"
FOTOS="${2:-}"
# Usa os arquivos do COMPOSE_FILE do .env (produção) ou o docker-compose.yml.
COMPOSE=(docker compose)

read -r -p "Isso substitui TODOS os dados atuais pelo backup. Digite RESTAURAR para continuar: " ok
[ "$ok" = "RESTAURAR" ] || { echo "cancelado"; exit 1; }

"${COMPOSE[@]}" stop api worker
"${COMPOSE[@]}" exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < "$BANCO"
if [ -n "$FOTOS" ]; then
  "${COMPOSE[@]}" run --rm -T --no-deps --entrypoint sh api -c 'rm -rf /data/uploads/* && tar -C /data -xzf -' < "$FOTOS"
fi
"${COMPOSE[@]}" up -d api worker
echo "restaurado"
