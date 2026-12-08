# Deploy do RG Comanda

> Guia completo de VPS (HTTPS com Caddy, backups com retenção de 14 dias,
> atualização) entra na Fase 10. Por enquanto, o essencial:

1. Instale Docker e o plugin Compose no servidor.
2. Clone o repositório e crie o `.env` a partir de `.env.example`, trocando
   **obrigatoriamente** `APP_ENV=prod`, `JWT_SECRET`, `FERNET_KEY`,
   `POSTGRES_PASSWORD` e `CORS_ORIGINS`.
   - `FERNET_KEY`: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
3. `docker compose up -d --build`.
4. Confira `curl http://localhost:8080/api/health`.

Em `APP_ENV=prod` a API aplica as migrations ao iniciar e cria o superadmin
(`SUPERADMIN_EMAIL`/`SUPERADMIN_SENHA`), mas **não** cria a loja de exemplo.
A API se recusa a iniciar em produção com `JWT_SECRET` curto (< 32 caracteres)
ou sem `FERNET_KEY`.

Banco gerenciado (fora do Compose): use PostgreSQL 16 e um usuário com
`CREATEROLE`, necessário para a migration criar o papel `rgcomanda_rls` do
Row Level Security.
