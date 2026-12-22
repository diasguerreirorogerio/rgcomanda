#!/usr/bin/env bash
# Backup diário do RG Comanda: banco (pg_dump) e fotos enviadas.
# Retenção local: 14 dias. Uso (na pasta do projeto):  scripts/backup.sh
# Agendar todo dia às 3h:  sudo scripts/backup-agendar.sh
#
# Cópia para fora da VPS (opcional, recomendado), configurada no .env:
#   BACKUP_RCLONE_DESTINO=remoto:pasta   destino do rclone (Drive, S3, B2, outra VPS)
#   BACKUP_AGE_DESTINATARIO=age1...      chave PÚBLICA do age: cifra antes de enviar
#   BACKUP_REMOTO_RETENCAO_DIAS=30       apaga do destino cópias mais velhas (0 = nunca)
#   BACKUP_DIR, BACKUP_RETENCAO_DIAS      pasta e retenção locais
# A chave privada do age NUNCA fica na VPS: guarde com o dono (sem ela não se
# restaura, e quem pegar a cópia não consegue ler).
set -euo pipefail

cd "$(dirname "$0")/.."

# Lê só as variáveis BACKUP_* do .env (sem executar o arquivo).
if [ -f .env ]; then
  while IFS='=' read -r chave valor; do
    case "$chave" in
      BACKUP_DIR | BACKUP_RETENCAO_DIAS | BACKUP_RCLONE_DESTINO | BACKUP_AGE_DESTINATARIO | BACKUP_REMOTO_RETENCAO_DIAS)
        valor="${valor%$'\r'}"
        valor="${valor#\"}"
        valor="${valor%\"}"
        valor="${valor#\'}"
        valor="${valor%\'}"
        # Variável já exportada no ambiente vence o .env.
        if [ -z "${!chave:-}" ]; then export "$chave=$valor"; fi
        ;;
    esac
  done < <(grep -E '^BACKUP_[A-Z_]+=' .env || true)
fi

DESTINO="${BACKUP_DIR:-/var/backups/rgcomanda}"
RETENCAO_DIAS="${BACKUP_RETENCAO_DIAS:-14}"
REMOTO="${BACKUP_RCLONE_DESTINO:-}"
AGE_DEST="${BACKUP_AGE_DESTINATARIO:-}"
REMOTO_RETENCAO="${BACKUP_REMOTO_RETENCAO_DIAS:-30}"
QUANDO="$(date -u +%Y%m%d-%H%M%S)"
STATUS="$DESTINO/ultimo-backup.json"
# Usa os arquivos do COMPOSE_FILE do .env (produção) ou o docker-compose.yml.
COMPOSE=(docker compose)

mkdir -p "$DESTINO"
chmod 700 "$DESTINO"

status() {
  # status ok|erro "mensagem": a última execução, para conferir de longe.
  local remoto=false
  [ -n "$REMOTO" ] && remoto=true
  printf '{"quando":"%s","status":"%s","mensagem":"%s","remoto":%s}\n' \
    "$(date -Is)" "$1" "${2//\"/\'}" "$remoto" > "$STATUS"
}
trap 'status erro "falhou na linha $LINENO"; echo "[$(date -Is)] ERRO na linha $LINENO" >&2' ERR

echo "[$(date -Is)] backup do banco"
"${COMPOSE[@]}" exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner' \
  > "$DESTINO/banco-$QUANDO.dump.tmp"
mv "$DESTINO/banco-$QUANDO.dump.tmp" "$DESTINO/banco-$QUANDO.dump"

echo "[$(date -Is)] backup das fotos"
"${COMPOSE[@]}" exec -T api tar -C /data -czf - uploads > "$DESTINO/fotos-$QUANDO.tar.gz.tmp"
mv "$DESTINO/fotos-$QUANDO.tar.gz.tmp" "$DESTINO/fotos-$QUANDO.tar.gz"

if [ -n "$REMOTO" ]; then
  if ! command -v rclone > /dev/null; then
    echo "rclone não instalado (BACKUP_RCLONE_DESTINO está no .env)" >&2
    false
  fi
  ENVIAR=("$DESTINO/banco-$QUANDO.dump" "$DESTINO/fotos-$QUANDO.tar.gz")
  if [ -n "$AGE_DEST" ]; then
    if ! command -v age > /dev/null; then
      echo "age não instalado (BACKUP_AGE_DESTINATARIO está no .env)" >&2
      false
    fi
    echo "[$(date -Is)] cifrando com age"
    CIFRADOS=()
    for arq in "${ENVIAR[@]}"; do
      age -r "$AGE_DEST" -o "$arq.age.tmp" "$arq"
      mv "$arq.age.tmp" "$arq.age"
      CIFRADOS+=("$arq.age")
    done
    ENVIAR=("${CIFRADOS[@]}")
  else
    echo "[$(date -Is)] AVISO: cópia remota sem cifra (defina BACKUP_AGE_DESTINATARIO)"
  fi
  echo "[$(date -Is)] enviando para $REMOTO"
  for arq in "${ENVIAR[@]}"; do
    rclone copyto "$arq" "$REMOTO/$(basename "$arq")"
  done
  # Confere que chegou com o mesmo tamanho.
  for arq in "${ENVIAR[@]}"; do
    rclone check --size-only --one-way "$(dirname "$arq")" "$REMOTO" --include "$(basename "$arq")"
  done
  if [ -n "$AGE_DEST" ]; then rm -f "${ENVIAR[@]}"; fi
  if [ "$REMOTO_RETENCAO" -gt 0 ]; then
    echo "[$(date -Is)] removendo do destino cópias com mais de $REMOTO_RETENCAO dias"
    rclone delete "$REMOTO" --min-age "${REMOTO_RETENCAO}d" --include 'banco-*' --include 'fotos-*'
  fi
fi

echo "[$(date -Is)] removendo backups locais com mais de $RETENCAO_DIAS dias"
find "$DESTINO" -maxdepth 1 -type f \( -name 'banco-*.dump' -o -name 'fotos-*.tar.gz' \) \
  -mtime +"$((RETENCAO_DIAS - 1))" -delete

status ok "banco-$QUANDO.dump"
ls -lh "$DESTINO" | tail -n 4
echo "[$(date -Is)] ok"
