"""scripts/backup.sh e scripts/backup-agendar.sh com docker, age e rclone
simulados (programas falsos no PATH): cópia local, cifra, envio para fora da
VPS, retenção, arquivo de status e o agendamento no cron."""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]

DOCKER = """#!/usr/bin/env bash
if [ -n "${FALHAR_DOCKER:-}" ]; then echo "docker caiu" >&2; exit 1; fi
case "$*" in
  *pg_dump*) printf 'DUMP-DO-BANCO' ;;
  *tar*) printf 'TAR-DAS-FOTOS' ;;
esac
"""
AGE = """#!/usr/bin/env bash
# age -r CHAVE -o SAIDA ENTRADA
echo "age $*" >> "$LOG_FALSOS"
{ printf 'CIFRADO:'; cat "$5"; } > "$4"
"""
RCLONE = """#!/usr/bin/env bash
echo "rclone $*" >> "$LOG_FALSOS"
if [ "$1" = copyto ]; then
  mkdir -p "$REMOTO_DIR"
  cp "$2" "$REMOTO_DIR/$(basename "$3")"
fi
"""


def _falso(pasta: Path, nome: str, conteudo: str) -> None:
    arq = pasta / nome
    arq.write_text(conteudo)
    arq.chmod(arq.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def projeto(tmp_path: Path) -> Path:
    proj = tmp_path / "rgcomanda"
    (proj / "scripts").mkdir(parents=True)
    for nome in ("backup.sh", "backup-agendar.sh"):
        shutil.copy(RAIZ / "scripts" / nome, proj / "scripts" / nome)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    _falso(bin_, "docker", DOCKER)
    _falso(bin_, "age", AGE)
    _falso(bin_, "rclone", RCLONE)
    return proj


def _rodar(proj: Path, script: str, *args: str, **env: str) -> subprocess.CompletedProcess:
    base = {
        "PATH": f"{proj.parent / 'bin'}:{os.environ['PATH']}",
        "HOME": str(proj.parent),
        "BACKUP_DIR": str(proj.parent / "backups"),
        "LOG_FALSOS": str(proj.parent / "falsos.log"),
        "REMOTO_DIR": str(proj.parent / "remoto"),
    }
    return subprocess.run(
        ["bash", str(proj / "scripts" / script), *args],
        env={**base, **env},
        capture_output=True,
        text=True,
        timeout=60,
    )


def _status(proj: Path) -> dict:
    return json.loads((proj.parent / "backups" / "ultimo-backup.json").read_text())


def test_backup_so_local(projeto: Path) -> None:
    r = _rodar(projeto, "backup.sh")
    assert r.returncode == 0, r.stderr
    arquivos = sorted(p.name for p in (projeto.parent / "backups").iterdir())
    assert any(a.startswith("banco-") and a.endswith(".dump") for a in arquivos)
    assert any(a.startswith("fotos-") and a.endswith(".tar.gz") for a in arquivos)
    banco = next((projeto.parent / "backups").glob("banco-*.dump"))
    assert banco.read_text() == "DUMP-DO-BANCO"
    assert _status(projeto)["status"] == "ok" and _status(projeto)["remoto"] is False
    assert not (projeto.parent / "falsos.log").exists()


def test_backup_cifrado_para_fora(projeto: Path) -> None:
    (projeto / ".env").write_text(
        "DATABASE_URL=postgresql://x\n"
        'BACKUP_RCLONE_DESTINO="meudrive:rgcomanda"\n'
        "BACKUP_AGE_DESTINATARIO=age1chavepublicadeteste\n"
        "BACKUP_REMOTO_RETENCAO_DIAS=45\n"
        "OUTRA=$(echo nao-executa)\n"
    )
    r = _rodar(projeto, "backup.sh")
    assert r.returncode == 0, r.stderr
    remoto = sorted(p.name for p in (projeto.parent / "remoto").iterdir())
    assert len(remoto) == 2 and all(n.endswith(".age") for n in remoto)
    assert (projeto.parent / "remoto" / remoto[0]).read_text().startswith("CIFRADO:")
    log = (projeto.parent / "falsos.log").read_text()
    assert "age -r age1chavepublicadeteste" in log
    assert "rclone copyto" in log and "meudrive:rgcomanda/banco-" in log
    assert "rclone delete meudrive:rgcomanda --min-age 45d" in log
    # O cifrado local é apagado; o original continua (retenção local).
    locais = [p.name for p in (projeto.parent / "backups").iterdir()]
    assert not any(n.endswith(".age") for n in locais)
    assert _status(projeto)["remoto"] is True and _status(projeto)["status"] == "ok"


def test_backup_falha_marca_erro(projeto: Path) -> None:
    r = _rodar(projeto, "backup.sh", FALHAR_DOCKER="1")
    assert r.returncode != 0
    assert _status(projeto)["status"] == "erro"


def test_rclone_ausente_falha(projeto: Path) -> None:
    (projeto.parent / "bin" / "rclone").unlink()
    r = _rodar(projeto, "backup.sh", BACKUP_RCLONE_DESTINO="x:y")
    assert r.returncode != 0 and "rclone não instalado" in r.stderr
    assert _status(projeto)["status"] == "erro"


def test_agendar(projeto: Path) -> None:
    cron = projeto.parent / "cron-backup"
    r = _rodar(projeto, "backup-agendar.sh", "4", CRON_ARQUIVO=str(cron))
    assert r.returncode == 0, r.stderr
    assert f"0 4 * * * root cd {projeto} && scripts/backup.sh" in cron.read_text()
    assert "AVISO: sem BACKUP_RCLONE_DESTINO" in r.stdout
    r = _rodar(projeto, "backup-agendar.sh", "25", CRON_ARQUIVO=str(cron))
    assert r.returncode == 1
