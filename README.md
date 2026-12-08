# RG Comanda

Comanda digital e autoatendimento por QR Code para padarias, lanchonetes, bares,
cafeterias e restaurantes. Uma solução **RG Connect**.

A especificação completa (produto, regras de negócio e fases) está em [`CLAUDE.md`](CLAUDE.md).

## Subir tudo com Docker

```bash
cp .env.example .env
docker compose up --build
```

- Front: http://localhost:8080 (rotas `/m/<token>`, `/painel`, `/atendente`, `/caixa`, `/admin`, `/plataforma`)
- API: http://localhost:8080/api (OpenAPI em `/api/docs`, healthcheck em `/api/health`)

Em `APP_ENV=dev` a API aplica as migrations e cria a loja de exemplo ao iniciar.

## Desenvolvimento local

Requisitos: Python 3.12, Node 22, PostgreSQL 16 e Redis.

### API

```bash
cd api
python3.12 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/alembic upgrade head
.venv/bin/python -m app.seed
.venv/bin/uvicorn app.main:app --reload
```

Worker: `.venv/bin/arq app.worker.WorkerSettings`

Testes (usam o banco `rgcomanda_test`, recriado a cada execução; ajuste com `TEST_DATABASE_URL`):

```bash
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

### Web

```bash
cd web
npm install
npm run dev     # http://localhost:5173, com proxy de /api para localhost:8000
npm test        # Vitest
npm run build   # checagem de tipos + build de produção
```

## Estrutura

```
api/   FastAPI, SQLAlchemy async, Alembic, worker ARQ
web/   Vite + Vue 3 + TypeScript + Pinia (PWA), uma área por pasta em src/
docs/  api.md e deploy.md
```
