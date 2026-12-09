"""BR Code (padrão EMV do Pix) para Pix estático "copia e cola".

Referência: Manual de Padrões para Iniciação do Pix (BACEN), anexo BR Code.
Cada campo é ID (2) + tamanho (2) + valor; o CRC16-CCITT fecha o payload."""

import unicodedata
from decimal import Decimal


def _campo(id_: str, valor: str) -> str:
    if len(valor) > 99:
        raise ValueError(f"campo {id_} longo demais")
    return f"{id_}{len(valor):02d}{valor}"


def crc16(payload: str) -> str:
    """CRC16-CCITT (polinômio 0x1021, inicial 0xFFFF), em hexadecimal maiúsculo."""
    crc = 0xFFFF
    for b in payload.encode():
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"


def _texto(t: str, limite: int) -> str:
    """Sem acento, maiúsculo, só ASCII imprimível (o padrão pede)."""
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    t = "".join(c for c in t if 32 <= ord(c) < 127).strip().upper()
    return t[:limite] or "NA"


def brcode_estatico(
    *, chave: str, nome: str, cidade: str, valor: Decimal | None, txid: str = "***"
) -> str:
    conta = _campo("00", "br.gov.bcb.pix") + _campo("01", chave.strip())
    partes = [
        _campo("00", "01"),  # formato
        _campo("26", conta),
        _campo("52", "0000"),  # MCC
        _campo("53", "986"),  # BRL
    ]
    if valor is not None:
        partes.append(_campo("54", f"{valor:.2f}"))
    partes += [
        _campo("58", "BR"),
        _campo("59", _texto(nome, 25)),
        _campo("60", _texto(cidade, 15)),
        _campo("62", _campo("05", txid[:25] or "***")),
    ]
    payload = "".join(partes) + "6304"
    return payload + crc16(payload)


def ler_campos(brcode: str) -> dict[str, str]:
    """Lê os campos de primeiro nível (para testes e diagnóstico)."""
    campos, i = {}, 0
    while i < len(brcode):
        id_, tam = brcode[i : i + 2], int(brcode[i + 2 : i + 4])
        campos[id_] = brcode[i + 4 : i + 4 + tam]
        i += 4 + tam
    return campos
