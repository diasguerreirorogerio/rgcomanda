"""scripts/atualizar.sh com docker simulado (programa falso no PATH) e um git
de verdade num repositório de teste: backup, git pull, reconstrução marcando a
versão, conferência da versão no ar e a reconstrução sem cache quando a tela
continua antiga. Também confere a configuração que faz a tela nova chegar
(versão nas imagens e cabeçalhos de cache do Nginx)."""

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

# Docker falso. "construida" guarda a versão da última build, "no_ar" a que
# subiu. MODO=velha_ate_sem_cache: a tela fica antiga até uma build sem
# cache. MODO=sempre_velha: a tela nunca muda.
DOCKER = r"""#!/usr/bin/env bash
echo "docker $*" >> "$LOG_FALSOS"
E="$ESTADO_DIR"
case "$*" in
  "compose version") echo "Docker Compose version v2.30.0" ;;
  "compose config --services") printf '%s\n' $SERVICOS ;;
  "compose build"*)
    echo "$RGCOMANDA_VERSAO" > "$E/construida"
    case "$*" in *--no-cache*) touch "$E/sem_cache" ;; esac
    ;;
  "compose up -d") cp "$E/construida" "$E/no_ar" ;;
  *"wget -qO- http://127.0.0.1/version.json")
    v="$(cat "$E/no_ar")"
    case "${MODO:-}" in
      sempre_velha) v=antiga ;;
      velha_ate_sem_cache) [ -f "$E/sem_cache" ] || v=antiga ;;
    esac
    printf '{"versao":"%s"}\n' "$v"
    ;;
  *"wget -qO- http://127.0.0.1/api/health")
    printf '{"status":"ok","produto":"RG Comanda","versao":"%s","checks":{}}' "$(cat "$E/no_ar")"
    ;;
  *"printenv APP_VERSAO") cat "$E/no_ar" ;;
esac
exit 0
"""

BACKUP_FALSO = """#!/usr/bin/env bash
echo "backup" >> "$LOG_FALSOS"
"""


def _git(pasta: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Teste",
        "GIT_AUTHOR_EMAIL": "teste@exemplo.com",
        "GIT_COMMITTER_NAME": "Teste",
        "GIT_COMMITTER_EMAIL": "teste@exemplo.com",
    }
    r = subprocess.run(
        ["git", *args], cwd=pasta, env=env, capture_output=True, text=True, check=True
    )
    return r.stdout.strip()


def _executavel(arq: Path, conteudo: str | None = None) -> None:
    if conteudo is not None:
        arq.write_text(conteudo)
    arq.chmod(arq.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def vps(tmp_path: Path) -> Path:
    """Repositório de origem com um commit novo ainda não baixado pela "VPS"."""
    origem = tmp_path / "origem.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origem))

    autor = tmp_path / "autor"
    _git(tmp_path, "clone", "-q", str(origem), str(autor))
    (autor / "scripts").mkdir()
    shutil.copy(RAIZ / "scripts" / "atualizar.sh", autor / "scripts" / "atualizar.sh")
    _executavel(autor / "scripts" / "atualizar.sh")
    _executavel(autor / "scripts" / "backup.sh", BACKUP_FALSO)
    (autor / "LEIAME").write_text("v1\n")
    _git(autor, "add", ".")
    _git(autor, "commit", "-q", "-m", "v1")
    _git(autor, "push", "-q", "origin", "HEAD:main")

    proj = tmp_path / "rgcomanda"
    _git(tmp_path, "clone", "-q", str(origem), str(proj))
    (proj / ".env").write_text("DOMINIO=comanda.exemplo.com\nCOMPOSE_FILE=a.yml:b.yml\n")

    (autor / "LEIAME").write_text("v2\n")
    _git(autor, "commit", "-q", "-am", "v2")
    _git(autor, "push", "-q", "origin", "HEAD:main")

    bin_ = tmp_path / "bin"
    bin_.mkdir()
    _executavel(bin_ / "docker", DOCKER)
    (tmp_path / "estado").mkdir()
    return proj


def _rodar(proj: Path, **env: str) -> subprocess.CompletedProcess:
    base = {
        "PATH": f"{proj.parent / 'bin'}:{os.environ['PATH']}",
        "HOME": str(proj.parent),
        "LOG_FALSOS": str(proj.parent / "falsos.log"),
        "ESTADO_DIR": str(proj.parent / "estado"),
        "SERVICOS": "postgres redis api worker web caddy",
        "ATUALIZAR_ESPERA_S": "0",
        "ATUALIZAR_INTERVALO_S": "0",
    }
    return subprocess.run(
        ["bash", str(proj / "scripts" / "atualizar.sh")],
        env={**base, **env},
        capture_output=True,
        text=True,
        timeout=60,
    )


def _log(proj: Path) -> str:
    arq = proj.parent / "falsos.log"
    return arq.read_text() if arq.exists() else ""


def test_atualiza_e_confere_a_versao(vps: Path) -> None:
    r = _rodar(vps)
    assert r.returncode == 0, r.stdout + r.stderr
    versao = _git(vps, "rev-parse", "--short", "HEAD")
    assert (vps / "LEIAME").read_text() == "v2\n"
    log = _log(vps)
    # Backup antes de reconstruir; build marcada com a versão do código novo.
    assert log.index("backup") < log.index("docker compose build api worker web")
    assert "--no-cache" not in log
    assert (vps.parent / "estado" / "construida").read_text().strip() == versao
    assert "docker compose up -d" in log
    assert "docker image prune -f" in log
    assert f"Pronto: versão {versao} no ar." in r.stdout


def test_tela_antiga_reconstroi_sem_cache(vps: Path) -> None:
    r = _rodar(vps, MODO="velha_ate_sem_cache")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ainda não é a nova" in r.stdout
    assert "tela (web):  antiga" in r.stdout
    assert "docker compose build --no-cache api worker web" in _log(vps)
    assert "Pronto: versão" in r.stdout


def test_tela_continua_antiga_para_com_erro(vps: Path) -> None:
    r = _rodar(vps, MODO="sempre_velha")
    assert r.returncode != 0
    assert "continua diferente da do código" in r.stderr
    assert "Pronto" not in r.stdout


def test_codigo_alterado_na_vps_para_antes_do_backup(vps: Path) -> None:
    (vps / "LEIAME").write_text("mexido na VPS\n")
    r = _rodar(vps)
    assert r.returncode != 0
    assert "arquivos do projeto alterados" in r.stderr
    log = _log(vps)
    assert "backup" not in log and "compose build" not in log
    assert (vps / "LEIAME").read_text() == "mexido na VPS\n"


def test_dominio_sem_modo_producao_para(vps: Path) -> None:
    r = _rodar(vps, SERVICOS="postgres redis api worker web")
    assert r.returncode != 0
    assert "COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml" in r.stderr
    assert "backup" not in _log(vps)


def test_sem_dominio_nao_exige_caddy(vps: Path) -> None:
    (vps / ".env").write_text("WEB_PORT=8080\n")
    r = _rodar(vps, SERVICOS="postgres redis api worker web")
    assert r.returncode == 0, r.stdout + r.stderr


# --- Configuração que faz a versão nova chegar até a tela --------------------


def test_imagens_recebem_a_versao() -> None:
    compose = (RAIZ / "docker-compose.yml").read_text()
    assert compose.count("VERSAO: ${RGCOMANDA_VERSAO:-dev}") == 2  # api (e worker) e web
    assert "build: *api-build" in compose

    web = (RAIZ / "web" / "Dockerfile").read_text()
    # O ARG vem antes da build: versão nova = tela construída de novo.
    assert web.index("ARG VERSAO") < web.index("npm run build")
    assert "dist/version.json" in web

    api = (RAIZ / "api" / "Dockerfile").read_text()
    assert "ENV APP_VERSAO=$VERSAO" in api


def _bloco(conf: str, cabeca: str) -> str:
    m = re.search(re.escape(cabeca) + r"\s*\{(.*?)\n    \}", conf, re.S)
    assert m, f"bloco {cabeca!r} não achado"
    return m.group(1)


def test_nginx_nao_guarda_tela_antiga() -> None:
    conf = (RAIZ / "web" / "nginx.conf").read_text()
    assert 'Cache-Control "no-cache" always' in _bloco(conf, "location / ")
    assert 'Cache-Control "no-cache" always' in _bloco(conf, "location = /sw.js ")
    assert 'Cache-Control "no-store" always' in _bloco(conf, "location = /version.json ")
    assert "immutable" in _bloco(conf, "location /assets/ ")
