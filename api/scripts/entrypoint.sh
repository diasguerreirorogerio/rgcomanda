#!/bin/sh
# Aplica migrations (e o seed em dev) antes de iniciar a API.
set -e

if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
    alembic upgrade head
    if [ "${APP_ENV:-dev}" = "dev" ]; then
        python -m app.seed
    fi
fi

exec "$@"
