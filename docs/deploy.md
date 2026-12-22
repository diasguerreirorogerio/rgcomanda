# Instalação do RG Comanda numa VPS Linux

Guia para colocar o RG Comanda no ar numa VPS (Ubuntu 22.04/24.04 ou Debian 12)
com HTTPS automático, backups diários e atualização com um comando.

**Servidor mínimo:** 2 vCPU, 4 GB de RAM e 40 GB de disco atendem cerca de
20 lojas com 50 mesas cada. Portas 80 e 443 liberadas no firewall.

## 1. Domínio

Crie um registro DNS do tipo **A** apontando para o IP da VPS, por exemplo
`comanda.minhaempresa.com.br`. Sem domínio próprio, dá para usar o
[sslip.io](https://sslip.io): `comanda.<IP>.sslip.io` já aponta para o IP
(ex.: `comanda.179.66.139.189.sslip.io`).

O certificado HTTPS só é emitido quando o domínio já aponta para a VPS e as
portas 80 e 443 estão abertas.

## 2. Docker

```bash
curl -fsSL https://get.docker.com | sh
```

Confira com `docker compose version` (precisa ser 2.24 ou mais novo).

## 3. Código

```bash
sudo git clone https://github.com/diasguerreirorogerio/rgcomanda.git /opt/rgcomanda
cd /opt/rgcomanda
sudo cp .env.example .env
sudo chmod 600 .env
```

## 4. Configuração (`.env`)

Edite com `sudo nano .env` e ajuste **todos** os itens abaixo:

| Variável | Valor |
|---|---|
| `APP_ENV` | `prod` |
| `PUBLIC_BASE_URL` | `https://SEU-DOMINIO` (vai nos QR Codes impressos) |
| `CORS_ORIGINS` | `["https://SEU-DOMINIO"]` |
| `DOMINIO` | `SEU-DOMINIO` (sem `https://`) |
| `EMAIL_HTTPS` | seu e-mail (avisos do Let's Encrypt) |
| `JWT_SECRET` | segredo aleatório (comando abaixo) |
| `FERNET_KEY` | chave de cifra das credenciais Pix (comando abaixo) |
| `POSTGRES_PASSWORD` | senha forte do banco |
| `SUPERADMIN_EMAIL` / `SUPERADMIN_SENHA` | seu acesso à área `/plataforma` |
| `PIX_PROVIDER_PADRAO` | `efi` para Pix com confirmação automática, ou deixe `fake` |
| `SMTP_*` | opcional: servidor de e-mail para o "Esqueci minha senha" (veja a seção 10) |
| `CADASTRO_ABERTO` | `true` para lojas se cadastrarem sozinhas em `/cadastro` (veja a seção 6) |

Gerar os segredos:

```bash
openssl rand -base64 48                      # JWT_SECRET
openssl rand -base64 32 | tr '+/' '-_'       # FERNET_KEY
openssl rand -base64 24                      # POSTGRES_PASSWORD
```

Remova a linha `DATABASE_URL` do `.env` ou deixe como está: o Compose monta a
URL do banco a partir de `POSTGRES_*`.

A API **se recusa a iniciar** em produção com `JWT_SECRET` curto (menos de 32
caracteres) ou sem `FERNET_KEY`.

> **Guarde a `FERNET_KEY` num lugar seguro.** Sem ela, as credenciais Pix
> gravadas pelas lojas não podem ser lidas e precisam ser cadastradas de novo.

## 5. Subir

Ative o modo produção (Caddy com HTTPS na frente) uma única vez:

```bash
echo 'COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml' | sudo tee -a .env
```

E suba:

```bash
sudo docker compose up -d --build
```

Na primeira vez leva alguns minutos. Depois confira:

```bash
curl https://SEU-DOMINIO/api/health
```

A resposta deve ser `{"status":"ok", ... "banco":"ok","redis":"ok"}`.

## 6. Primeira loja

1. Abra `https://SEU-DOMINIO/plataforma` e entre com o `SUPERADMIN_EMAIL`.
2. Clique em **Nova loja**: nome, endereço do cardápio (slug), plano e o
   usuário dono. A loja já nasce com mesas, balcão e cardápio de exemplo.
3. O dono entra em `https://SEU-DOMINIO/admin`, ajusta o cardápio, configura o
   Pix e imprime os QR Codes em **Mesas e QR**.

Em produção o sistema **não** cria a loja de exemplo "Pão Quente". Se ela já
existe no banco (por exemplo, porque o servidor rodou antes com `APP_ENV=dev`),
fora de `dev` o login com a senha de exemplo `rgcomanda123` é recusado. Para
gerar senhas novas para os usuários dela:

```bash
sudo docker compose exec api python -m app.cli proteger-exemplo
```

Ou suspenda a loja em `/plataforma`.

### Cadastro pelo próprio dono

Com `CADASTRO_ABERTO=true` no `.env`, a tela de login mostra **Cadastre sua
loja** (`https://SEU-DOMINIO/cadastro`). O dono informa o nome da loja, o
endereço (slug), os próprios dados e aceita os termos. A loja nasce no plano
Free, com 10 mesas, balcão e cardápio de exemplo, e o dono já entra no
`/admin`. Cada IP cria no máximo 3 lojas por hora. Você muda o plano depois
em `/plataforma`.

### Mensalidades

Em `/plataforma`, seção **Cobrança das lojas**:

1. Defina o valor mensal de cada plano (zero = sem cobrança), o dia do
   vencimento e a tolerância em dias.
2. Configure o Pix **da plataforma**, onde as lojas pagam: Pix estático (você
   confere o extrato e clica em **marcar paga**) ou Efí (confirma sozinho).
   Na Efí, use uma **chave Pix diferente** das chaves das lojas: a Efí aceita
   um único webhook por chave. Clique em **Testar Pix** para cadastrar o
   webhook.
3. O worker gera a fatura do mês todo dia às 06h20 (Brasília). O mês em que
   a loja foi criada não é cobrado. **Gerar faturas agora** faz o mesmo na
   hora.
4. O dono paga em **Admin › Assinatura**. Depois do vencimento mais a
   tolerância, os pedidos pelo QR daquela loja ficam bloqueados (o cliente vê
   "chame o atendente"); a equipe continua entrando e lançando pedidos.
   Pagar libera na hora.

## 7. Backups

O script `scripts/backup.sh` salva o banco (`pg_dump`) e as fotos dos
produtos em `/var/backups/rgcomanda`, apagando cópias locais com mais de 14
dias, e grava o resultado da última execução em `ultimo-backup.json` na mesma
pasta.

Teste uma vez à mão:

```bash
sudo /opt/rgcomanda/scripts/backup.sh
```

Agende todo dia às 3h (rode de novo com outra hora para trocar):

```bash
sudo /opt/rgcomanda/scripts/backup-agendar.sh 3
```

### Cópia diária para fora da VPS

Se o servidor for perdido, os backups dele vão junto. O script manda a cópia
para fora com o [rclone](https://rclone.org) (Google Drive, S3, Backblaze B2,
outra VPS por SFTP…) e, de preferência, cifrada com o
[age](https://age-encryption.org), para que quem pegar o arquivo não consiga
ler. Nenhuma senha fica no repositório.

1. Na VPS: `sudo apt install rclone age`.
2. Configure o destino uma vez: `sudo rclone config` (o nome que você der,
   ex. `meudrive`, vai no `.env`).
3. **No seu computador** (não na VPS), gere a chave: `age-keygen -o
   rgcomanda-backup.key`. Guarde esse arquivo em lugar seguro: sem ele não dá
   para restaurar. Copie só a linha `# public key: age1...`.
4. No `.env` da VPS:

```bash
BACKUP_RCLONE_DESTINO=meudrive:rgcomanda-backups
BACKUP_AGE_DESTINATARIO=age1...   # a chave PÚBLICA
BACKUP_REMOTO_RETENCAO_DIAS=30    # apaga do destino cópias mais velhas (0 = nunca)
```

5. Rode `sudo scripts/backup.sh` e confira os arquivos `.age` no destino.

Sem `BACKUP_AGE_DESTINATARIO` a cópia vai sem cifra (o log avisa). Se o
`rclone` ou o `age` faltarem, o script para com erro e `ultimo-backup.json`
fica com `"status":"erro"`. O script confere o tamanho de cada arquivo no
destino depois de enviar.

Para restaurar uma cópia cifrada, baixe do destino e decifre no seu computador
com `age -d -i rgcomanda-backup.key banco-AAAAMMDD-HHMMSS.dump.age >
banco.dump`, depois use o restaurar abaixo.

Variáveis opcionais: `BACKUP_DIR` (pasta) e `BACKUP_RETENCAO_DIAS` (padrão 14).

### Restaurar

```bash
cd /opt/rgcomanda
sudo scripts/restaurar.sh /var/backups/rgcomanda/banco-AAAAMMDD-HHMMSS.dump \
  /var/backups/rgcomanda/fotos-AAAAMMDD-HHMMSS.tar.gz
```

O script pede confirmação, para a API, substitui **todo** o banco pelo backup
e sobe a API de novo.

### Trocar para um domínio próprio

Para sair do `sslip.io` e usar, por exemplo, `app.rgcomanda.com.br`:

1. No painel do seu domínio, crie um registro **A** de `app` apontando para o
   IP da VPS e espere propagar (`ping app.rgcomanda.com.br` deve responder o
   IP).
2. No `.env`, troque `DOMINIO`, `PUBLIC_BASE_URL` e `CORS_ORIGINS` pelo novo
   endereço (com `https://` nos dois últimos).
3. Aplique:
   ```bash
   sudo docker compose up -d
   ```
   O Caddy emite o certificado HTTPS do domínio novo sozinho em até um
   minuto. Se o HTTPS fica num proxy próprio (Nginx, outro Caddy), troque o
   domínio lá também.
4. **Reimprima os QR Codes** de todas as lojas: o endereço antigo está dentro
   deles. Se quiser manter os QR antigos funcionando, deixe o domínio antigo
   apontando para a VPS e redirecione-o para o novo no proxy.
5. **Pix:** em cada loja com Efí e na cobrança da plataforma, clique em
   **Testar** de novo, para a Efí passar a avisar o endereço novo.
6. Os usuários entram de novo no endereço novo (as sessões ficam presas ao
   domínio antigo).

## 8. Atualizar

```bash
cd /opt/rgcomanda
sudo scripts/atualizar.sh
```

O script faz tudo em ordem e para com uma mensagem clara se algo der errado:

1. confere que o modo produção está ligado (`COMPOSE_FILE` no `.env`) e que
   ninguém alterou arquivos do projeto na VPS;
2. faz o backup (`scripts/backup.sh`);
3. baixa o código novo (`git pull`);
4. reconstrói a API, o worker e a tela marcando a versão (o commit) nas
   imagens. Como a versão muda a cada atualização, a tela é sempre refeita e
   não sai do cache de uma build antiga;
5. sobe tudo (as migrations do banco rodam sozinhas quando a API sobe);
6. confere a versão que está no ar na tela (`/version.json`), na API
   (`/api/health`) e no worker. Se alguma continuar antiga, reconstrói sem
   cache e confere de novo.

No fim aparece `Pronto: versão abc1234 no ar.`. A mesma versão aparece no
rodapé das telas internas (admin, caixa, atendente), então dá para conferir no
próprio celular. O app aberto no celular ou no computador procura a versão nova
sozinho ao voltar para ele e recarrega.

Para ver a versão no ar a qualquer momento:

```bash
curl https://SEU-DOMINIO/version.json
```

> Não atualize só com `docker compose up -d --build`: funciona, mas não marca
> a versão nem confere se a tela nova ficou no ar.

## 9. Pix com a Efí

1. Na conta Efí, crie uma aplicação com a API Pix e baixe o certificado `.p12`.
2. No `/admin` da loja, aba **Pix**, escolha o modo "PSP", informe a chave Pix,
   Client ID, Client Secret e o certificado. Use primeiro o ambiente de
   **homologação**.
3. Clique em **Testar**: o sistema valida as credenciais e cadastra o webhook
   (`https://SEU-DOMINIO/api/webhooks/pix/efi/<slug-da-loja>`).
4. Faça um Pix de teste e confira se o pagamento é confirmado sozinho.

Mesmo sem webhook, um job confere as cobranças pendentes a cada 2 minutos.

## 10. Operação

| O quê | Comando |
|---|---|
| Atualizar | `sudo scripts/atualizar.sh` |
| Versão no ar | `curl https://SEU-DOMINIO/version.json` |
| Ver estado dos serviços | `sudo docker compose ps` |
| Logs da API | `sudo docker compose logs -f --tail 100 api` |
| Reiniciar tudo | `sudo docker compose restart` |
| Parar tudo | `sudo docker compose down` (os dados ficam nos volumes) |
| Espaço em disco | `sudo docker system df` |

Os logs da API são JSON, com `loja_id`, `sessao_id` e `pedido_id`.

**Nunca rode `docker compose down -v`**: o `-v` apaga os volumes, ou seja, o
banco e as fotos.

### Senhas

- Cada usuário troca a própria senha em **Minha senha**, no topo das áreas
  internas. Os outros aparelhos conectados com a senha antiga são
  desconectados.
- **Esqueci minha senha**, na tela de login, envia um link válido por 30
  minutos. Precisa de um servidor de e-mail nas variáveis `SMTP_*` (Gmail com
  senha de app, Brevo, Amazon SES, Zoho etc.). Sem SMTP, nenhum e-mail sai (em `dev`
  o link aparece no log da API).
- O dono ou gerente redefine a senha da equipe em **Admin › Usuários**.
- Sem e-mail configurado, gere uma senha nova pelo servidor:

```bash
sudo docker compose exec api python -m app.cli nova-senha SLUG-DA-LOJA email@da.pessoa
sudo docker compose exec api python -m app.cli nova-senha --superadmin seu@email
```

### Pedido online (retirada e entrega)

Em **Admin › Pedido online**, ligue a opção, escolha retirada e/ou entrega,
cadastre os bairros com a taxa e copie o link (`https://<domínio>/p/<loja>`)
para o WhatsApp, o Instagram e o Google. Os pedidos aparecem no atendente como
"Pedido online" e na cozinha com 🛵 Entrega ou 🛍 Retirada.

### Impressão automática na cozinha

No painel da cozinha, o botão **🖨 Imprimir sozinho** imprime cada pedido novo
em 80 mm. Ligue em **um aparelho só**, senão cada pedido sai em todas as
impressoras. Para não aparecer a janela de impressão a cada pedido, abra o
Chrome desse computador com a opção `--kiosk-printing` (atalho do Windows:
botão direito › Propriedades › Destino, acrescente ` --kiosk-printing` no fim)
e deixe a impressora térmica como padrão.

### Impressão térmica direta (sem navegador)

Para imprimir na impressora térmica (ESC/POS, 80 mm ou 58 mm) sem janela do
navegador, use o programa `agente/rgcomanda_impressora.py`. Ele roda no
computador da loja, busca os pedidos novos pela internet e imprime cada um, com
os itens só dos setores escolhidos (ex.: uma impressora na cozinha, outra no
bar). Usa só Python 3.9 ou mais novo, sem instalar pacotes (no Windows com
impressora USB, `pip install pywin32`).

1. Em **Admin › Impressoras**, crie a impressora, marque os setores e copie o
   comando com o token (ele aparece uma vez só; se perder, use **Gerar outro
   token**).
2. Baixe o programa no computador da loja:
   `https://raw.githubusercontent.com/<usuário>/rgcomanda/main/agente/rgcomanda_impressora.py`
3. Teste com `--tela` (mostra o pedido no terminal, sem imprimir) e depois
   escolha a saída:

```bash
# Impressora de rede (porta 9100)
python3 rgcomanda_impressora.py --url https://<domínio> --token rgci_... --tcp 192.168.0.50:9100
# Linux com impressora USB
python3 rgcomanda_impressora.py --url https://<domínio> --token rgci_... --arquivo /dev/usb/lp0
# Windows, pelo nome da impressora instalada
py rgcomanda_impressora.py --url https://<domínio> --token rgci_... --windows "POS-80"
```

Para iniciar junto com o computador:
- **Linux:** um serviço systemd com `Restart=always` e
  `Environment=RGCOMANDA_TOKEN=rgci_...` (assim o token não fica na linha de
  comando).
- **Windows:** Agendador de Tarefas › Criar tarefa › Disparador "Ao fazer
  logon" › Ação `py` com os argumentos acima.

O pedido só é marcado como impresso depois que a impressora aceita os dados;
se a impressora ou a internet cair, ele sai quando voltar. No painel da cozinha,
o botão 🖨 do cartão manda o pedido de novo para as impressoras térmicas. Com
impressora térmica cadastrada, não use também o "Imprimir sozinho" do painel,
senão o pedido sai duas vezes.

O mesmo agente imprime as **etiquetas de produção** que a cozinha pede na tela
🏷 Etiquetas do painel (use `--sem-etiquetas` numa impressora que não deve
imprimi-las). Com `--balanca COM3` (Windows) ou `--balanca /dev/ttyUSB0`
(Linux), ele também lê a **balança** pela porta serial (9600 bauds, protocolo
Toledo/Filizola; precisa de `pip install pyserial`) e manda o peso para a loja,
e o atendente ou o caixa toca em "Ler balança" ao lançar um produto por kg. Para
testar sem balança: `--balanca-teste 0.512`. A leitura com balança física não
foi testada; só o protocolo simulado.

## 11. Segurança aplicada

- HTTPS com certificado automático (Caddy + Let's Encrypt) e HSTS.
- Só as portas 80 e 443 ficam abertas; banco, Redis e API ficam na rede interna
  do Docker.
- Cabeçalhos de segurança (CSP, `X-Frame-Options`, `nosniff`) no front e na API.
- Limites por IP: 1.200 requisições/min no geral, 5 logins/min, 60 pedidos/min.
  Por mesa: 10 pedidos/min. Ajuste em `RATE_LIMIT_*` no `.env` (0 desliga).
- O WebSocket da equipe usa um ticket de uso único, e o token de acesso nunca
  aparece em URL nem em log.
- Recomendado também: `sudo ufw allow 22,80,443/tcp && sudo ufw enable`, e
  atualizações automáticas do sistema (`unattended-upgrades`).

## 12. Testes de carga e de ponta a ponta

Rodam de uma máquina de desenvolvimento contra uma instalação **de teste**
(`APP_ENV=dev`, com a loja de exemplo). Não rode contra a produção.

- **Carga (50 mesas):** ver instruções em `loadtest/locustfile.py`. Suba a API
  com `RATE_LIMIT_IP_MIN=0` e `RATE_LIMIT_PEDIDOS_IP_MIN=0`, porque todo o
  tráfego do teste sai de um único IP.
- **Fluxo cliente → cozinha → caixa:** `cd web && E2E_URL=http://localhost:8080 npm run e2e`.
  O teste faz 4 logins; espere 1 minuto entre duas execuções (limite de login).

## Windows (só para testes)

No Windows, instale o Docker Desktop (com WSL2), baixe o código e rode
`docker compose up -d --build` na pasta do projeto. O sistema abre em
`http://localhost:8080`. Para produção, use uma VPS Linux.

## Fotos num armazenamento S3 (opcional)

Por padrão as fotos ficam no disco da VPS (e entram no backup). Para guardá-las
num serviço compatível com S3 (AWS S3, Cloudflare R2, Backblaze B2, MinIO):

1. Crie um bucket com **leitura pública** dos objetos.
2. No `.env`: `STORAGE_BACKEND=s3`, `S3_BUCKET`, `S3_ACCESS_KEY`,
   `S3_SECRET_KEY`, `S3_REGION`, `S3_ENDPOINT` (vazio na AWS) e, se usar CDN
   ou domínio próprio, `S3_PUBLIC_URL`.
3. `sudo docker compose up -d`.

As fotos já enviadas antes da troca continuam apontando para o disco local.
Envie-as de novo ou copie a pasta `uploads` para o bucket mantendo o caminho e
ajuste as URLs no banco. Com S3, o backup das fotos fica por conta do provedor.

## Banco gerenciado

Para usar um PostgreSQL 16 fora do Compose, defina `DATABASE_URL` no `.env` e
use um usuário com `CREATEROLE`, necessário para a migration criar o papel
`rgcomanda_rls` do Row Level Security.
