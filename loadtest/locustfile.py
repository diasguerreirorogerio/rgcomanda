"""Teste de carga do RG Comanda: 50 mesas fazendo pedidos ao mesmo tempo.

Cada usuário virtual é uma mesa: abre o cardápio, consulta a conta e envia
pedidos com Idempotency-Key. Um usuário extra faz o papel da cozinha,
consultando o painel. Ao final, o Locust mostra tempos e falhas por rota.

Uso (com a loja de exemplo em APP_ENV=dev):

    pip install locust
    RG_LOJA=pao-quente RG_EMAIL=dono@paoquente.dev.br RG_SENHA=rgcomanda123 \\
      locust -f loadtest/locustfile.py --host http://localhost:8080 \\
      --headless -u 51 -r 10 -t 3m

A loja precisa ter pelo menos 50 mesas (o teste cria as que faltarem) e a API
deve rodar com RATE_LIMIT_PEDIDOS_IP_MIN=0 e RATE_LIMIT_IP_MIN=0, porque todo o
tráfego do teste sai de um único IP.
"""

import itertools
import os
import random
import threading
import uuid

from locust import HttpUser, between, events, task
from locust.clients import HttpSession

MESAS = int(os.getenv("RG_MESAS", "50"))
_dados: dict = {}
_trava = threading.Lock()
_proxima = itertools.count()


def _login(client) -> dict[str, str]:
    r = client.post(
        "/api/auth/login",
        json={
            "loja": os.environ["RG_LOJA"],
            "email": os.environ["RG_EMAIL"],
            "senha": os.environ["RG_SENHA"],
        },
        name="/api/auth/login",
    )
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@events.test_start.add_listener
def _preparar(environment, **_kw) -> None:
    """Garante as mesas e escolhe produtos simples (sem adicional obrigatório)."""
    with HttpSession(environment.host, environment.events.request, user=None) as s:
        h = _login(s)
        pontos = s.get("/api/admin/pontos", headers=h).json()
        mesas = [p for p in pontos if p["tipo"] == "mesa" and p["ativo"]]
        for n in range(len(mesas) + 1, MESAS + 1):
            r = s.post(
                "/api/admin/pontos",
                headers=h,
                json={"tipo": "mesa", "identificador": f"Carga {n:02d}"},
            )
            r.raise_for_status()
            mesas.append(r.json())
        cardapio = s.get(f"/api/publico/{mesas[0]['qr_token']}/cardapio").json()
    produtos = [
        p["id"]
        for c in cardapio["categorias"]
        if c.get("disponivel_agora", True)
        for p in c["produtos"]
        if p["disponivel"] and p.get("unidade", "un") == "un"
        and not any(g["obrigatorio"] or g["min_escolhas"] for g in p["grupos"])
    ]
    if not produtos:
        raise RuntimeError("Nenhum produto disponível sem adicional obrigatório.")
    _dados.update(tokens=[m["qr_token"] for m in mesas[:MESAS]], produtos=produtos)


class Mesa(HttpUser):
    weight = MESAS
    wait_time = between(5, 15)

    def on_start(self) -> None:
        with _trava:
            i = next(_proxima)
        self.token = _dados["tokens"][i % len(_dados["tokens"])]
        self.client.get(f"/api/publico/{self.token}", name="/api/publico/[qr]")
        self.client.get(f"/api/publico/{self.token}/cardapio", name="/api/publico/[qr]/cardapio")

    @task(3)
    def ver_cardapio(self) -> None:
        self.client.get(f"/api/publico/{self.token}/cardapio", name="/api/publico/[qr]/cardapio")

    @task(2)
    def ver_conta(self) -> None:
        with self.client.get(
            f"/api/publico/{self.token}/sessao", name="/api/publico/[qr]/sessao", catch_response=True
        ) as r:
            if r.status_code == 404:  # mesa ainda sem pedido: esperado
                r.success()

    @task(1)
    def pedir(self) -> None:
        itens = [
            {"produto_id": pid, "quantidade": random.randint(1, 2)}
            for pid in random.sample(_dados["produtos"], k=min(2, len(_dados["produtos"])))
        ]
        chave = str(uuid.uuid4())
        for _ in range(2):  # reenvio com a mesma chave simula rede instável
            self.client.post(
                f"/api/publico/{self.token}/pedidos",
                json={"itens": itens},
                headers={"Idempotency-Key": chave},
                name="/api/publico/[qr]/pedidos",
            )


class Cozinha(HttpUser):
    weight = 1
    fixed_count = 1
    wait_time = between(1, 3)

    def on_start(self) -> None:
        self.h = _login(self.client)

    @task
    def painel(self) -> None:
        r = self.client.get("/api/painel/pedidos", headers=self.h, name="/api/painel/pedidos")
        if r.status_code == 401:
            self.h = _login(self.client)
