#!/bin/sh
# Aplica migrations e o seed (superadmin; loja de exemplo só em dev) antes de iniciar a API.
set -e

if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
    alembic upgrade head
    python -m app.seed
fi

exec "$@"
