/**
 * Fluxo principal: cliente pede pelo QR → cozinha prepara → caixa recebe e
 * fecha a conta. Usa a loja de exemplo "pao-quente" (APP_ENV=dev).
 */
import {
  devices,
  expect,
  test,
  type Browser,
  type Page,
} from "@playwright/test";

const LOJA = "pao-quente";
const SENHA = "rgcomanda123";
const MESA = "Mesa 09";

async function entrar(
  browser: Browser,
  email: string,
  destino: string,
): Promise<Page> {
  const p = await (
    await browser.newContext({ viewport: { width: 1280, height: 900 } })
  ).newPage();
  await p.goto(`/entrar?redirect=${destino}`);
  await p.fill("input[name=loja]", LOJA);
  await p.fill("input[name=email]", email);
  await p.fill("input[name=senha]", SENHA);
  await p.click("button[type=submit]");
  return p;
}

async function qrDaMesa(p: Page): Promise<string> {
  return p.evaluate(
    async ({ loja, senha, mesa }) => {
      const r = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ loja, email: `dono@paoquente.dev.br`, senha }),
      });
      const t = (await r.json()).access_token;
      const l = await (
        await fetch("/api/admin/pontos", {
          headers: { Authorization: `Bearer ${t}` },
        })
      ).json();
      return l.find((x: { identificador: string }) => x.identificador === mesa)
        .qr_token as string;
    },
    { loja: LOJA, senha: SENHA, mesa: MESA },
  );
}

test("cliente → cozinha → caixa", async ({ browser }) => {
  const erros: string[] = [];

  // Caixa abre o turno (se ainda não houver um aberto).
  const caixa = await entrar(browser, "caixa@paoquente.dev.br", "/caixa");
  caixa.on("pageerror", (e) => erros.push(`caixa: ${e}`));
  await expect(
    caixa.locator("text=/Caixa (aberto|fechado)/").first(),
  ).toBeVisible();
  if (await caixa.locator("input[name=fundo]").count()) {
    await caixa.fill("input[name=fundo]", "100,00");
    await caixa.click('button:has-text("Abrir caixa")');
    await expect(caixa.locator("text=Caixa aberto").first()).toBeVisible();
  }

  // Cozinha com o painel aberto.
  const cozinha = await entrar(browser, "cozinha@paoquente.dev.br", "/painel");
  cozinha.on("pageerror", (e) => erros.push(`cozinha: ${e}`));
  await expect(cozinha.locator(".coluna").first()).toBeVisible();

  // Cliente escaneia o QR e pede.
  const token = await qrDaMesa(caixa);
  const cliente = await (
    await browser.newContext({ ...devices["iPhone 13"] })
  ).newPage();
  cliente.on("pageerror", (e) => erros.push(`cliente: ${e}`));
  await cliente.goto(`/m/${token}`);
  for (const nome of ["Coxinha", "Pão de queijo"]) {
    await cliente.click(`.produto:has-text("${nome}")`);
    await cliente.click(".adicionar");
  }
  await cliente.click(".barra-carrinho button");
  const enviado = Date.now();
  await cliente.click('button:has-text("Enviar pedido")');
  const titulo = cliente.locator("#t-enviado");
  await expect(titulo).toBeVisible();
  const numero = (await titulo.innerText()).match(/Pedido (\d+)/)![1];

  // Aparece na cozinha ao vivo, sem recarregar.
  const cartao = cozinha.locator(`.cartao:has-text("#${numero}")`);
  await expect(cartao).toBeVisible({ timeout: 5000 });
  console.log(`pedido chegou à cozinha em ${Date.now() - enviado} ms`);
  await expect(cartao).toContainText("Coxinha");

  // Cozinha avança até "pronto"; o cliente acompanha.
  await cartao.locator(".avancar").click(); // em preparo
  await cozinha
    .locator(`.coluna:nth-child(2) .cartao:has-text("#${numero}") .avancar`)
    .click(); // pronto
  await expect(
    cozinha.locator(`.coluna:nth-child(3) .cartao:has-text("#${numero}")`),
  ).toBeVisible();
  await cliente.click("text=Acompanhar pedido");
  await expect(cliente.locator("text=/Pronto/i").first()).toBeVisible({
    timeout: 5000,
  });

  // Caixa recebe em dinheiro com troco e fecha a conta.
  const conta = caixa.locator(`.item:has-text("${MESA}")`);
  await expect(conta).toBeVisible({ timeout: 5000 });
  await conta.click();
  await expect(caixa.locator("[data-teste=pendente]")).toBeVisible();
  await caixa.fill("input[name=recebido]", "9999,00");
  await caixa.click("form.pagamento button[type=submit]");
  await expect(caixa.locator(".troco.destaque")).toBeVisible();
  await caixa.click('button:has-text("Fechar conta")');
  await expect(caixa.locator(".ok")).toBeVisible();

  // Com certificado de teste (autoassinado) o navegador recusa o service worker.
  const ignorar = process.env.E2E_IGNORAR_CERT
    ? /ServiceWorker.*SSL certificate/
    : null;
  expect(erros.filter((e) => !ignorar?.test(e))).toEqual([]);
});
