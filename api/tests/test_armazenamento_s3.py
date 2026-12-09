"""Armazenamento S3 (compatível) com moto simulando o serviço."""

import boto3
import pytest
from moto import mock_aws

from app.services.armazenamento import ArmazenamentoLocal, ArmazenamentoS3


@pytest.fixture
def s3():
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="fotos")
        yield ArmazenamentoS3(
            bucket="fotos", access_key="x", secret_key="y", url_publica="https://cdn.exemplo.com/"
        )


async def test_salvar_ler_remover(s3: ArmazenamentoS3):
    url = await s3.salvar("loja1/produto.webp", b"abc", "image/webp")
    assert url == "https://cdn.exemplo.com/loja1/produto.webp"
    obj = s3.cliente.get_object(Bucket="fotos", Key="loja1/produto.webp")
    assert obj["ContentType"] == "image/webp"
    assert "immutable" in obj["CacheControl"]
    assert await s3.ler(url) == b"abc"
    await s3.remover(url)
    assert await s3.ler(url) is None


async def test_url_de_outro_lugar_e_ignorada(s3: ArmazenamentoS3):
    assert await s3.ler("https://outro.com/x.webp") is None
    await s3.remover("https://outro.com/x.webp")  # não explode


async def test_caminho_com_ponto_ponto_recusado(s3: ArmazenamentoS3):
    with pytest.raises(ValueError):
        await s3.salvar("../x.webp", b"", "image/webp")


def test_url_padrao_com_endpoint():
    with mock_aws():
        a = ArmazenamentoS3(
            bucket="b", endpoint="https://minio.local:9000/", access_key="x", secret_key="y"
        )
    assert a.url_base == "https://minio.local:9000/b"


async def test_local_ler(tmp_path):
    a = ArmazenamentoLocal(tmp_path)
    url = await a.salvar("l/a.webp", b"oi", "image/webp")
    assert await a.ler(url) == b"oi"
    assert await a.ler("/api/arquivos/../../etc/passwd") is None
