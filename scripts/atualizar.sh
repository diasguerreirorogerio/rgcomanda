#!/usr/bin/env bash
# Atualiza o RG Comanda na VPS e confere que a versão nova ficou no ar.
# Uso (na pasta do projeto):  sudo scripts/atualizar.sh
#
# O que faz, em ordem:
#   1. confere o modo produção (COMPOSE_FILE no .env) e que não há mudança
#      local no código;
#   2. backup (scripts/backup.sh);
#   3. git pull (só avança, nunca mistura);
#   4. reconstrói api, worker e web marcando a versão (commit) nas imagens:
#      como a versão muda a cada atualização, a tela é sempre refeita;
#   5. sobe tudo (as migrations rodam quando a API sobe);
#   6. confere a versão que está sendo servida: /version.json (tela),
#      /api/health (API) e a do worker. Se alguma continuar antiga, reconstrói
#      sem cache e confere de novo. Se ainda assim não bater, para com erro.
#
# Variáveis opcionais: ATUALIZAR_ESPERA_S (padrão 180) é quanto esperar a
# versão nova responder; ATUALIZAR_INTERVALO_S (padrão 3) é o intervalo entre
# as conferências.
set -euo pipefail

cd "$(dirname "$0")/.."

ESPERA_S="${ATUALIZAR_ESPERA_S:-180}"
INTERVALO_S="${ATUALIZAR_INTERVALO_S:-3}"

passo() { printf '\n==> %s\n' "$*"; }
erro() {
  printf '\nERRO: %s\n' "$*" >&2
  exit 1
}

command -v git >/dev/null || erro "git não encontrado."
command -v docker >/dev/null || erro "docker não encontrado."
docker compose version >/dev/null 2>&1 || erro "docker compose não encontrado (precisa do plugin compose)."

# --- 1. Conferências antes de mexer em qualquer coisa -----------------------
passo "Conferindo a configuração"
[ -f .env ] || erro "não achei o .env nesta pasta ($(pwd))."

servicos="$(docker compose config --services)" || erro "o docker compose não conseguiu ler a configuração (veja a mensagem acima)."
if grep -qE '^DOMINIO=.+' .env && ! grep -qx caddy <<<"$servicos"; then
  erro "o .env tem DOMINIO, mas o modo produção (Caddy) não está ligado.
Rode uma vez:
  echo 'COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml' | sudo tee -a .env
e depois este script de novo."
fi

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  git status --short --untracked-files=no >&2
  erro "há arquivos do projeto alterados aqui na VPS (lista acima). O git pull poderia
misturar ou falhar. Guarde ou desfaça essas mudanças (git stash ou git checkout -- ARQUIVO)
e rode de novo."
fi

antes="$(git rev-parse --short HEAD)"

# --- 2. Backup --------------------------------------------------------------
passo "Backup do banco e das fotos"
scripts/backup.sh

# --- 3. Código novo ---------------------------------------------------------
passo "Baixando o código novo"
git pull --ff-only || erro "o git pull falhou (veja a mensagem acima). Nada foi reconstruído."

VERSAO="$(git rev-parse --short HEAD)"
export RGCOMANDA_VERSAO="$VERSAO"
if [ "$antes" = "$VERSAO" ]; then
  echo "O código já estava na versão $VERSAO; reconstruindo e conferindo assim mesmo."
else
  echo "Versão $antes -> $VERSAO"
fi

# --- 4 e 5. Reconstruir e subir ----------------------------------------------
construir_e_subir() {
  passo "Reconstruindo as imagens (versão $VERSAO)${1:+ sem cache}"
  docker compose build ${1:+--no-cache} api worker web
  passo "Subindo os serviços"
  docker compose up -d
}

# --- 6. Conferir o que está no ar ---------------------------------------------
versao_em() { grep -o '"versao": *"[^"]*"' | head -n1 | sed 's/.*"\([^"]*\)"$/\1/'; }

versao_web() { docker compose exec -T web wget -qO- http://127.0.0.1/version.json 2>/dev/null | versao_em; }
versao_api() { docker compose exec -T web wget -qO- http://127.0.0.1/api/health 2>/dev/null | versao_em; }
versao_worker() { docker compose exec -T worker printenv APP_VERSAO 2>/dev/null | tr -d '\r'; }

# Espera até tela, API e worker responderem com a versão nova (ou o tempo acabar).
conferir() {
  local limite=$((SECONDS + ESPERA_S))
  while :; do
    web="$(versao_web || true)"
    api="$(versao_api || true)"
    worker="$(versao_worker || true)"
    if [ "$web" = "$VERSAO" ] && [ "$api" = "$VERSAO" ] && [ "$worker" = "$VERSAO" ]; then
      return 0
    fi
    [ "$SECONDS" -ge "$limite" ] && return 1
    sleep "$INTERVALO_S"
  done
}

mostrar() {
  echo "  tela (web):  ${web:-sem resposta}"
  echo "  API:         ${api:-sem resposta}"
  echo "  worker:      ${worker:-sem resposta}"
  echo "  esperado:    $VERSAO"
}

construir_e_subir
passo "Conferindo a versão no ar"
if ! conferir; then
  echo "A versão no ar ainda não é a nova:"
  mostrar
  echo "Reconstruindo sem cache para garantir."
  construir_e_subir sem-cache
  passo "Conferindo a versão no ar de novo"
  if ! conferir; then
    mostrar
    erro "a versão no ar continua diferente da do código. Veja os logs:
  sudo docker compose ps
  sudo docker compose logs --tail 100 api web"
  fi
fi
mostrar

# Imagens antigas sem nome (sobras das builds anteriores) só ocupam disco.
docker image prune -f >/dev/null 2>&1 || true

passo "Pronto: versão $VERSAO no ar."
echo "A versão aparece no rodapé das telas internas (admin, caixa, atendente)."
echo "Celulares e computadores com o app aberto recarregam sozinhos ao voltar para ele."
