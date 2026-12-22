#!/usr/bin/env python3
"""RG Comanda · agente de impressão térmica (ESC/POS) e da balança.

Roda no computador da loja, busca os pedidos novos e as etiquetas de produção
na API e imprime direto na impressora térmica, sem janela do navegador. Com
`--balanca`, também lê o peso da balança pela porta serial e manda para a API
(o atendente toca em "Ler balança" ao lançar um produto por kg). Só usa a
biblioteca padrão do Python 3.9+ (no Windows com impressora USB instalada,
precisa do pywin32; para a balança, do pyserial).

Uso:
    python rgcomanda_impressora.py --url https://app.exemplo.com.br \\
        --token rgci_... --tcp 192.168.0.50:9100

Saídas possíveis (escolha uma):
    --tcp HOST[:PORTA]   impressora de rede (porta 9100, a mais comum)
    --arquivo CAMINHO    Linux: /dev/usb/lp0; também serve para arquivo de teste
    --windows NOME       Windows: nome da impressora instalada (pip install pywin32)
    --tela               só mostra na tela (para testar sem imprimir)

Balança (opcional, protocolo Toledo/Filizola: pede com ENQ, responde STX peso ETX):
    --balanca PORTA      COM3 no Windows, /dev/ttyUSB0 no Linux (pip install pyserial)
    --balanca-teste KG   finge uma balança com este peso (para testar sem balança)

O token também pode vir da variável RGCOMANDA_TOKEN. Use --uma-vez para
buscar uma vez e sair (bom para testar ou agendar). --sem-etiquetas não imprime
as etiquetas de produção nesta impressora.
"""

from __future__ import annotations

import argparse
import json
import threading
import os
import platform
import socket
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation
from typing import Any

VERSAO = "1.1.0"

ESC = b"\x1b"
GS = b"\x1d"
INICIAR = ESC + b"@"
TABELA_CP860 = ESC + b"t\x03"  # página de código PC860 (português)
NEGRITO = ESC + b"E\x01"
NORMAL = ESC + b"E\x00"
ALTO = GS + b"!\x11"  # largura e altura dobradas
TAMANHO_NORMAL = GS + b"!\x00"
CENTRO = ESC + b"a\x01"
ESQUERDA = ESC + b"a\x00"
AVANCAR = ESC + b"d\x04"
CORTAR = GS + b"V\x42\x00"  # corte parcial com avanço
SETORES = {"cozinha": "COZINHA", "chapa": "CHAPA", "bar": "BAR", "balcao": "BALCÃO"}


# --- Texto ---------------------------------------------------------------------------


def _codificar(texto: str) -> bytes:
    """PC860 cobre os acentos do português; o resto vira a letra sem acento."""
    try:
        return texto.encode("cp860")
    except UnicodeEncodeError:
        saida = bytearray()
        for ch in texto:
            try:
                saida += ch.encode("cp860")
            except UnicodeEncodeError:
                base = unicodedata.normalize("NFD", ch).encode("ascii", "ignore")
                saida += base or b"?"
        return bytes(saida)


def _quebrar(texto: str, largura: int) -> list[str]:
    """Quebra por palavras sem passar da largura (palavra enorme é cortada)."""
    linhas: list[str] = []
    atual = ""
    for p in texto.split():
        while len(p) > largura:
            if atual:
                linhas.append(atual)
                atual = ""
            linhas.append(p[:largura])
            p = p[largura:]
        if not p:
            continue
        if atual and len(atual) + 1 + len(p) > largura:
            linhas.append(atual)
            atual = p
        else:
            atual = f"{atual} {p}" if atual else p
    if atual:
        linhas.append(atual)
    return linhas or [""]


def _qtd(item: dict[str, Any]) -> str:
    q = item["quantidade"]
    if item.get("unidade") == "kg":
        return f"{float(q):.3f}".replace(".", ",") + " kg"
    return f"{int(float(q))}x"


def _contato(entrega: dict[str, Any]) -> str:
    return " · ".join(x for x in (entrega.get("nome"), entrega.get("telefone")) if x)


def montar_ticket(pedido: dict[str, Any], *, colunas: int = 48, loja: str = "") -> bytes:
    """Bytes ESC/POS de um pedido, pronto para a impressora."""
    largura_alta = colunas // 2  # texto em tamanho duplo ocupa 2 colunas
    out = bytearray(INICIAR + TABELA_CP860)

    def linha(
        texto: str = "", *, alto: bool = False, negrito: bool = False, recuo: int = 0
    ) -> None:
        nonlocal out
        lim = (largura_alta if alto else colunas) - recuo
        for parte in _quebrar(texto, lim) if texto else [""]:
            parte = " " * recuo + parte
            if alto:
                out += ALTO
            if negrito:
                out += NEGRITO
            out += _codificar(parte) + b"\n"
            if negrito:
                out += NORMAL
            if alto:
                out += TAMANHO_NORMAL

    out += CENTRO
    if loja:
        linha(loja, negrito=True)
    setores = sorted({SETORES.get(i.get("setor", ""), "") for i in pedido["itens"]} - {""})
    if setores:
        linha(" / ".join(setores))
    entrega = pedido.get("entrega") or {}
    if entrega.get("modalidade") == "entrega":
        linha("ENTREGA", alto=True, negrito=True)
    elif entrega.get("modalidade") == "retirada":
        linha("RETIRADA", alto=True, negrito=True)
    if entrega.get("agendado_texto"):
        linha(f"PARA {entrega['agendado_texto']}", alto=True, negrito=True)
    linha(pedido["ponto"], alto=True, negrito=True)
    linha(f"Pedido #{pedido['numero']:03d} · {pedido['hora']}", negrito=True)
    if pedido.get("nome_cliente"):
        linha(pedido["nome_cliente"])
    out += ESQUERDA
    linha("-" * colunas)
    for item in pedido["itens"]:
        linha(f"{_qtd(item)} {item['nome']}", alto=True, negrito=True)
        for c in item.get("inclui") or []:
            linha(f"- {c}", recuo=2)
        for a in item.get("adicionais") or []:
            linha(f"+ {a}", recuo=2)
        if item.get("observacao"):
            linha(f"OBS: {item['observacao']}", negrito=True, recuo=2)
    if pedido.get("observacao"):
        linha("-" * colunas)
        linha(f"OBS DO PEDIDO: {pedido['observacao']}", negrito=True)
    if entrega.get("modalidade") == "entrega":
        linha("-" * colunas)
        linha(_contato(entrega), negrito=True)
        endereco = entrega.get("endereco") or ""
        if entrega.get("complemento"):
            endereco += f", {entrega['complemento']}"
        linha(endereco)
        linha(entrega.get("bairro") or "")
        if entrega.get("referencia"):
            linha(f"Ref.: {entrega['referencia']}")
    elif entrega.get("modalidade") == "retirada":
        linha(_contato(entrega))
    if entrega.get("pagar_com"):
        forma = {"dinheiro": "dinheiro", "cartao": "cartão", "pix": "Pix"}
        texto = f"Paga em: {forma.get(entrega['pagar_com'], entrega['pagar_com'])}"
        if entrega.get("troco_para"):
            texto += f" (troco para R$ {entrega['troco_para']})".replace(".", ",")
        linha(texto, negrito=True)
    linha("-" * colunas)
    out += AVANCAR + CORTAR
    return bytes(out)


def montar_etiqueta(etq: dict[str, Any], *, colunas: int = 48, loja: str = "") -> bytes:
    """Bytes ESC/POS de uma etiqueta de produção (repetida `copias` vezes)."""
    out = bytearray(INICIAR + TABELA_CP860)

    def linha(texto: str = "", *, alto: bool = False, negrito: bool = False) -> None:
        nonlocal out
        lim = colunas // 2 if alto else colunas
        for parte in _quebrar(texto, lim) if texto else [""]:
            out += (ALTO if alto else b"") + (NEGRITO if negrito else b"")
            out += _codificar(parte) + b"\n"
            out += (NORMAL if negrito else b"") + (TAMANHO_NORMAL if alto else b"")

    for _ in range(max(1, int(etq.get("copias") or 1))):
        out += CENTRO
        linha(etq["nome"].upper(), alto=True, negrito=True)
        out += ESQUERDA
        linha("-" * colunas)
        linha(f"PREPARO:  {etq['preparo']}")
        linha(f"VALIDADE: {etq['validade']}", negrito=True)
        if etq.get("conservacao"):
            linha(f"Conservação: {etq['conservacao']}")
        if etq.get("lote"):
            linha(f"Lote: {etq['lote']}")
        linha(f"Resp.: {etq['responsavel']}")
        if loja:
            linha(loja)
        out += AVANCAR + CORTAR
    return bytes(out)


# --- Balança -------------------------------------------------------------------------

STX, ETX, ENQ = b"\x02", b"\x03", b"\x05"


def interpretar_peso(resposta: bytes) -> tuple[Decimal | None, bool]:
    """Resposta Toledo/Filizola: STX + 5 ou 6 caracteres + ETX.
    Só dígitos: peso em gramas (estável). "IIIII": instável. Outro: sem peso."""
    ini, fim = resposta.find(STX), resposta.rfind(ETX)
    if ini < 0 or fim <= ini:
        return None, False
    corpo = resposta[ini + 1 : fim].decode("ascii", errors="replace").strip()
    if corpo and set(corpo) == {"I"}:
        return None, False
    corpo = corpo.replace(",", ".")
    try:
        if "." in corpo:
            return Decimal(corpo), True
        if corpo.isdigit():
            return Decimal(int(corpo)) / 1000, True
    except InvalidOperation:
        pass
    return None, False


class Balanca:
    def __init__(self, porta: str | None, teste: str | None) -> None:
        self.teste = Decimal(teste.replace(",", ".")) if teste else None
        self.porta = None
        if porta and self.teste is None:
            import serial  # type: ignore[import-not-found]  # pip install pyserial

            self.porta = serial.Serial(porta, 9600, timeout=1)

    def ler(self) -> tuple[Decimal | None, bool]:
        if self.teste is not None:
            return self.teste, True
        assert self.porta is not None
        self.porta.reset_input_buffer()
        self.porta.write(ENQ)
        return interpretar_peso(self.porta.read(16))


def loop_balanca(api: "Api", balanca: Balanca, intervalo: float = 1.0) -> None:
    ultimo = None
    while True:
        try:
            peso, estavel = balanca.ler()
            if peso is not None or ultimo is not None:
                api.balanca(peso if peso is not None else Decimal("0"), estavel and peso is not None)
                ultimo = peso
        except Exception as e:  # noqa: BLE001 - a balança nunca derruba a impressão
            print(f"[erro] balança: {e}", file=sys.stderr)
            time.sleep(5)
        time.sleep(intervalo)


# --- Saídas --------------------------------------------------------------------------


def imprimir(dados: bytes, args: argparse.Namespace) -> None:
    if args.tela:
        texto = dados.decode("cp860", errors="replace")
        limpo = "".join(ch for ch in texto if ch in "\n" or ch.isprintable())
        print(limpo)
        return
    if args.tcp:
        host, _, porta = args.tcp.partition(":")
        with socket.create_connection((host, int(porta or 9100)), timeout=10) as s:
            s.sendall(dados)
        return
    if args.arquivo:
        with open(args.arquivo, "ab") as f:
            f.write(dados)
        return
    if args.windows:
        import win32print  # type: ignore[import-not-found]

        h = win32print.OpenPrinter(args.windows)
        try:
            win32print.StartDocPrinter(h, 1, ("RG Comanda", None, "RAW"))
            win32print.StartPagePrinter(h)
            win32print.WritePrinter(h, dados)
            win32print.EndPagePrinter(h)
            win32print.EndDocPrinter(h)
        finally:
            win32print.ClosePrinter(h)
        return
    raise SystemExit("Escolha uma saída: --tcp, --arquivo, --windows ou --tela.")


# --- API -----------------------------------------------------------------------------


class Api:
    def __init__(self, url: str, token: str) -> None:
        self.base = url.rstrip("/") + "/api/impressao"
        self.token = token

    def _req(self, metodo: str, caminho: str, corpo: Any = None) -> Any:
        dados = json.dumps(corpo).encode() if corpo is not None else None
        req = urllib.request.Request(
            self.base + caminho,
            data=dados,
            method=metodo,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": f"rgcomanda-impressora/{VERSAO}",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read() or b"null")

    def pendentes(self) -> dict[str, Any]:
        return self._req("GET", "/pendentes")

    def etiquetas(self) -> dict[str, Any]:
        return self._req("GET", "/etiquetas")

    def confirmar_etiquetas(self, ids: list[str]) -> None:
        self._req("POST", "/etiquetas/confirmar", {"etiquetas": ids})

    def balanca(self, peso: Decimal, estavel: bool) -> None:
        self._req("POST", "/balanca", {"peso_kg": str(peso), "estavel": estavel})

    def confirmar(self, ids: list[str]) -> None:
        self._req(
            "POST",
            "/confirmar",
            {
                "pedidos": ids,
                "agente": {"versao": VERSAO, "sistema": platform.system()},
            },
        )


def rodada(api: Api, args: argparse.Namespace) -> int:
    lote = api.pendentes()
    feitos: list[str] = []
    for p in lote["pedidos"]:
        try:
            imprimir(montar_ticket(p, colunas=lote.get("colunas", 48), loja=lote["loja"]), args)
        except OSError as e:
            print(f"[erro] impressora: {e}. Tento de novo na próxima rodada.", file=sys.stderr)
            break
        feitos.append(p["id"])
        print(f"[ok] {p['ponto']} · pedido {p['numero']:03d}")
    if feitos or args.uma_vez:
        api.confirmar(feitos)
    if not getattr(args, "sem_etiquetas", True):
        imprimir_etiquetas(api, args)
    return len(feitos)


def imprimir_etiquetas(api: Api, args: argparse.Namespace) -> int:
    try:
        lote = api.etiquetas()
    except urllib.error.HTTPError as e:
        if e.code == 404:  # servidor antigo, sem etiquetas
            args.sem_etiquetas = True
            return 0
        raise
    feitas: list[str] = []
    for etq in lote["etiquetas"]:
        try:
            imprimir(montar_etiqueta(etq, colunas=lote.get("colunas", 48), loja=lote["loja"]), args)
        except OSError as e:
            print(f"[erro] impressora: {e}. Tento de novo na próxima rodada.", file=sys.stderr)
            break
        feitas.append(etq["id"])
        print(f"[ok] etiqueta {etq['nome']}")
    if feitas:
        api.confirmar_etiquetas(feitas)
    return len(feitas)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="RG Comanda: impressão térmica direta")
    ap.add_argument("--url", required=True, help="endereço do RG Comanda (https://...)")
    ap.add_argument("--token", default=os.environ.get("RGCOMANDA_TOKEN"))
    saida = ap.add_mutually_exclusive_group()
    saida.add_argument("--tcp")
    saida.add_argument("--arquivo")
    saida.add_argument("--windows")
    saida.add_argument("--tela", action="store_true")
    ap.add_argument("--intervalo", type=float, default=3.0, help="segundos entre buscas")
    ap.add_argument("--uma-vez", action="store_true")
    ap.add_argument("--sem-etiquetas", action="store_true", help="não imprime etiquetas")
    ap.add_argument("--balanca", help="porta serial da balança (COM3, /dev/ttyUSB0)")
    ap.add_argument("--balanca-teste", help="peso fixo em kg, para testar sem balança")
    args = ap.parse_args(argv)
    if not args.token:
        ap.error("informe --token ou a variável RGCOMANDA_TOKEN")
    if not (args.tcp or args.arquivo or args.windows or args.tela):
        ap.error("escolha uma saída: --tcp, --arquivo, --windows ou --tela")

    api = Api(args.url, args.token)
    print(f"RG Comanda · impressão {VERSAO}. Ctrl+C para sair.")
    if args.balanca or args.balanca_teste:
        balanca = Balanca(args.balanca, args.balanca_teste)
        threading.Thread(target=loop_balanca, args=(api, balanca), daemon=True).start()
        print("Balança ligada: o peso vai para a tela de lançar pedido.")
    espera = args.intervalo
    while True:
        try:
            rodada(api, args)
            espera = args.intervalo
        except urllib.error.HTTPError as e:
            if e.code == 401:
                print("[erro] token inválido ou impressora desativada no admin.", file=sys.stderr)
                return 2
            print(f"[erro] servidor respondeu {e.code}.", file=sys.stderr)
            espera = min(60.0, espera * 2)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            print(f"[erro] sem conexão com o servidor: {e}", file=sys.stderr)
            espera = min(60.0, espera * 2)
        if args.uma_vez:
            return 0
        try:
            time.sleep(espera)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
