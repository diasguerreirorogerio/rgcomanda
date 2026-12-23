<script setup lang="ts">
/**
 * Cardápio do cliente (/m/<qr_token>), sem login e sem instalar nada.
 * A marca em destaque é a da loja; a do RG Comanda fica discreta no rodapé.
 */
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { gravar, ler } from '@/shared/armazenamento'
import { paraDecimal } from '@/shared/dinheiro'
import type { PixInfo } from '@/shared/pix/pix'
import RodapeMarca from '@/shared/components/RodapeMarca.vue'
import { formatarHora, formatarReais, quandoAbre } from '@/shared/formato'
import CarrinhoFolha from './CarrinhoFolha.vue'
import WifiCartao from './WifiCartao.vue'
import { useCarrinho } from './carrinho'
import { deCentavos, paraCentavos } from './centavos'
import ContaSessao from './ContaSessao.vue'
import CupomCampo from './CupomCampo.vue'
import AvaliacaoCartao from './AvaliacaoCartao.vue'
import FidelidadeCartao from './FidelidadeCartao.vue'
import { corDoTexto } from './escolhas'
import { itensParaRepetir } from './repetir'
import ChamarGarcom from './ChamarGarcom.vue'
import type { MotivoChamado } from '@/shared/chamado'
import PrecoProduto from './PrecoProduto.vue'
import ProdutoFolha from './ProdutoFolha.vue'
import { filtrarCardapio } from './busca'
import { FILTROS, aplicarFiltros, rotulos, temAlergenos, type Filtro } from '@/shared/alergenos'
import { checkoutSeguro, idiomaInicial, NOME_IDIOMA, type CartaoInfo } from './cartao'
import { textoServe } from './tipos'
import type {
  Cardapio,
  Categoria,
  ErroItem,
  DadosEntrega,
  InfoQr,
  Pedido,
  PedidoCriado,
  Produto,
  Sessao,
} from './tipos'

// Carregada só quando o cliente vai pagar: não pesa no cardápio.
const PixFolha = defineAsyncComponent(() => import('./PixFolha.vue'))

const props = defineProps<{ token: string }>()
const carrinho = useCarrinho()
carrinho.iniciar(props.token)

const estado = ref<'carregando' | 'erro' | 'pronto'>('carregando')
const erroTela = ref<{ titulo: string; texto: string }>({ titulo: '', texto: '' })
const info = ref<InfoQr | null>(null)
const cardapio = ref<Cardapio | null>(null)
const sessao = ref<Sessao | null>(null)

const aba = ref<'cardapio' | 'conta'>('cardapio')
const busca = ref('')
const filtros = ref<Filtro[]>([])
const categoriaAtiva = ref<string | null>(null)
const produtoAberto = ref<Produto | null>(null)
const carrinhoAberto = ref(false)
const enviando = ref(false)
const erroEnvio = ref<string | null>(null)
const errosItens = ref<Record<string, string>>({})
const enviado = ref<Pedido | null>(null)
const atualizando = ref(false)
const aviso = ref<string | null>(null)
const chamando = ref<'garcom' | 'conta' | null>(null)
const confirmarConta = ref(false)
const erroChamado = ref<string | null>(null)
const pix = ref<PixInfo | null>(null)
const pixOcupado = ref(false)
const pixErro = ref<string | null>(null)
const valorParte = ref('')
const erroParte = ref<string | null>(null)
const chavePix = `rgc:pix:${props.token}`

/** Balcão/totem: segredo da sessão deste aparelho, para acompanhar o pedido. */
const chaveSessao = `rgc:sessao:${props.token}`
const cabecalhoSessao = (): Record<string, string> => {
  const s = ler(chaveSessao)
  return s ? { 'X-Sessao': s } : {}
}

const ehMesa = computed(() => info.value?.ponto.tipo === 'mesa')
const online = computed(() =>
  info.value?.ponto.tipo === 'online' ? (info.value.loja.online ?? null) : null,
)
/** Cozinha cheia: a equipe segurou os pedidos. Volta sozinho quando a hora passa. */
const agora = ref(Date.now())
const relogio = setInterval(() => (agora.value = Date.now()), 10_000)
const pausadaAte = computed(() => {
  const ate = info.value?.loja.pausada_ate
  return ate && new Date(ate).getTime() > agora.value ? ate : null
})
const abertaAgora = computed(() => !!info.value?.loja.aberta && !pausadaAte.value)
/** Pedido online com hora marcada vale também com a loja fechada ou pausada. */
const agendavel = computed(() => !!online.value?.agendamento && !info.value?.loja.indisponivel)
const podePedir = computed(() => abertaAgora.value || agendavel.value)
const tempoPreparo = computed(() => info.value?.loja.tempo_preparo_min ?? null)

const estiloLoja = computed(() => {
  const cor = info.value?.loja.cor_primaria
  if (!cor) return {}
  return {
    '--cor-primaria': cor,
    '--cor-primaria-escura': cor,
    '--cor-sobre-primaria': corDoTexto(cor),
  }
})

const porId = computed(() => {
  const m = new Map<string, Produto>()
  for (const c of cardapio.value?.categorias ?? []) for (const p of c.produtos) m.set(p.id, p)
  return m
})

const categoriaDoProduto = computed(() => {
  const m = new Map<string, Categoria>()
  for (const c of cardapio.value?.categorias ?? []) for (const p of c.produtos) m.set(p.id, c)
  return m
})

const destaques = computed(() =>
  (cardapio.value?.destaques ?? []).map((id) => porId.value.get(id)).filter((p): p is Produto => !!p),
)

const maisPedidos = computed(() =>
  (cardapio.value?.mais_pedidos ?? []).map((id) => porId.value.get(id)).filter((p): p is Produto => !!p),
)

const categoriasVisiveis = computed(() =>
  aplicarFiltros(filtrarCardapio(cardapio.value?.categorias ?? [], busca.value), filtros.value),
)
const mostraFiltros = computed(() => temAlergenos(cardapio.value?.categorias ?? []))

function alternarFiltro(f: Filtro): void {
  filtros.value = filtros.value.includes(f)
    ? filtros.value.filter((x) => x !== f)
    : [...filtros.value, f]
}

function podePedirProduto(p: Produto): boolean {
  return (
    podePedir.value &&
    p.disponivel &&
    // Agendando, vale o horário marcado: quem confere é o servidor.
    (agendavel.value || !!categoriaDoProduto.value.get(p.id)?.disponivel_agora)
  )
}

const sugestoesDoAberto = computed(() =>
  (produtoAberto.value?.sugestoes ?? [])
    .map((id) => porId.value.get(id))
    .filter((p): p is Produto => !!p && podePedirProduto(p)),
)

const chaveIdioma = 'rgc:idioma'
const idioma = ref<string>('pt')
const idiomas = computed(() => info.value?.loja.idiomas ?? ['pt'])
const boasVindas = computed(() =>
  idioma.value !== 'pt'
    ? info.value?.loja.boas_vindas_idiomas?.[idioma.value] || info.value?.loja.mensagem_boas_vindas
    : info.value?.loja.mensagem_boas_vindas,
)

const urlCardapio = (lingua: string): string =>
  `/publico/${encodeURIComponent(props.token)}/cardapio${lingua !== 'pt' ? `?idioma=${lingua}` : ''}`

async function trocarIdioma(lingua: string): Promise<void> {
  idioma.value = lingua
  gravar(chaveIdioma, lingua)
  document.documentElement.lang = lingua === 'pt' ? 'pt-BR' : lingua
  try {
    cardapio.value = await api<Cardapio>(urlCardapio(lingua))
  } catch {
    // mantém o cardápio que já está na tela
  }
}

async function carregar(): Promise<void> {
  estado.value = 'carregando'
  try {
    const i = await api<InfoQr>(`/publico/${encodeURIComponent(props.token)}`, {
      headers: cabecalhoSessao(),
    })
    idioma.value = idiomaInicial(i.loja.idiomas ?? ['pt'], ler(chaveIdioma), navigator.languages ?? [])
    const c = await api<Cardapio>(urlCardapio(idioma.value))
    info.value = i
    cardapio.value = c
    sessao.value = i.sessao
    categoriaAtiva.value = c.categorias[0]?.id ?? null
    document.title = `${i.loja.nome} · ${i.ponto.identificador}`
    estado.value = 'pronto'
    conectarEventos()
    void retomarPix()
    const volta = new URLSearchParams(window.location.search).get('pagamento')
    if (volta) void acompanharCartao(volta)
  } catch (e) {
    estado.value = 'erro'
    if (e instanceof ErroApi && e.codigo === 'qr_invalido') {
      erroTela.value = {
        titulo: 'QR Code não reconhecido',
        texto: 'Este código não está ativo. Peça ajuda a um atendente.',
      }
    } else {
      erroTela.value = {
        titulo: 'Não foi possível abrir o cardápio',
        texto:
          e instanceof ErroApi && e.status === 0
            ? 'Sem conexão com a internet. Verifique o sinal e tente de novo.'
            : 'Tente novamente em instantes.',
      }
    }
  }
}

async function atualizarSessao(): Promise<void> {
  atualizando.value = true
  try {
    sessao.value = await api<Sessao>(`/publico/${encodeURIComponent(props.token)}/sessao`, {
      headers: cabecalhoSessao(),
    })
  } catch (e) {
    if (e instanceof ErroApi && e.codigo === 'sessao_nao_encontrada') sessao.value = null
    // outros erros: mantém o que já está na tela
  } finally {
    atualizando.value = false
  }
}

// --- Tempo real (SSE) -------------------------------------------------------------
let fonte: EventSource | null = null
let sondagem: ReturnType<typeof setInterval> | null = null
let recarga: ReturnType<typeof setTimeout> | null = null
let avisoTimer: ReturnType<typeof setTimeout> | null = null

function recarregarEmBreve(): void {
  recarga ??= setTimeout(() => {
    recarga = null
    void atualizarSessao()
  }, 200)
}

function mostrarAviso(texto: string): void {
  aviso.value = texto
  navigator.vibrate?.([200, 100, 200])
  if (avisoTimer) clearTimeout(avisoTimer)
  avisoTimer = setTimeout(() => (aviso.value = null), 15_000)
}

function conectarEventos(): void {
  fonte?.close()
  fonte = null
  if (typeof EventSource === 'undefined') {
    // Navegador sem SSE: consulta a cada 20 s.
    sondagem ??= setInterval(() => void atualizarSessao(), 20_000)
    return
  }
  const s = ler(chaveSessao)
  const q = !ehMesa.value && s ? `?sessao=${encodeURIComponent(s)}` : ''
  const f = new EventSource(`/api/publico/${encodeURIComponent(props.token)}/eventos${q}`)
  fonte = f
  // A cada (re)conexão recarrega: avisos perdidos fora do ar não deixam a tela errada.
  f.addEventListener('ola', () => {
    if (sessao.value) recarregarEmBreve()
  })
  f.addEventListener('pedido', (e) => {
    recarregarEmBreve()
    try {
      const d = JSON.parse((e as MessageEvent).data) as { numero?: number; status?: string }
      if (d.status === 'pronto' && d.numero) {
        const n = String(d.numero).padStart(3, '0')
        mostrarAviso(
          ehMesa.value
            ? `Pedido ${n} pronto! Já vai para a sua mesa.`
            : `Pedido ${n} pronto! Retire no balcão.`,
        )
      }
    } catch {
      // aviso malformado: a recarga já basta
    }
  })
  f.addEventListener('chamado', () => recarregarEmBreve())
  f.addEventListener('pagamento', (e) => {
    recarregarEmBreve()
    try {
      const d = JSON.parse((e as MessageEvent).data) as { pagamento_id?: string }
      if (pix.value && d.pagamento_id === pix.value.id) void atualizarPix()
    } catch {
      // aviso malformado: a recarga já basta
    }
  })
  // Mesa transferida ou contas juntadas pelo atendente.
  f.addEventListener('sessao', () => recarregarEmBreve())
}

async function chamar(tipo: 'garcom' | 'conta', motivo: MotivoChamado | null = null): Promise<void> {
  if (chamando.value) return
  chamando.value = tipo
  erroChamado.value = null
  try {
    const r = await api<{ sessao: Sessao }>(`/publico/${encodeURIComponent(props.token)}/chamados`, {
      method: 'POST',
      json: motivo ? { tipo, motivo } : { tipo },
      headers: cabecalhoSessao(),
    })
    const antes = sessao.value
    sessao.value = r.sessao
    if (!antes && ehMesa.value) conectarEventos()
    confirmarConta.value = false
  } catch (e) {
    erroChamado.value = e instanceof ErroApi ? e.message : 'Não foi possível chamar. Tente de novo.'
  } finally {
    chamando.value = null
  }
}

const garcomChamado = computed(() => !!sessao.value?.chamados?.includes('garcom'))
const contaPedida = computed(() => !!sessao.value?.chamados?.includes('conta'))

// --- Pix ----------------------------------------------------------------------------
let sondagemPix: ReturnType<typeof setInterval> | null = null

/** Folha para dizer do que precisa. */
const escolhendoMotivo = ref(false)
async function chamarGarcom(motivo: MotivoChamado | null): Promise<void> {
  await chamar('garcom', motivo)
  escolhendoMotivo.value = false
}

const urlPix = (sufixo = ''): string =>
  `/publico/${encodeURIComponent(props.token)}/pagamentos${sufixo}`

const pendenteCentavos = computed(() =>
  sessao.value ? paraCentavos(sessao.value.total) - paraCentavos(sessao.value.total_pago) : 0,
)
/** Houve consumo e tudo já foi pago (ex.: Pix confirmado): nada a pedir. */
const contaPaga = computed(
  () => !!sessao.value && paraCentavos(sessao.value.total) > 0 && pendenteCentavos.value <= 0,
)
watch(contaPaga, (paga) => {
  if (paga) confirmarConta.value = false
})
/** A loja fecha sozinha a conta paga e entregue: avisa em vez de sumir com ela. */
const contaEncerrada = ref(false)
const sessaoEncerradaId = ref<string | null>(null)
watch(sessao, (nova, antiga) => {
  // Depois de encerrada, a tela só agradece, mesmo que outra pessoa abra uma
  // conta nova na mesa: quem quiser pedir de novo escaneia o QR outra vez.
  if (nova || contaEncerrada.value) return
  // A conta sumiu (fechada no caixa ou sozinha). Só se fecha conta toda paga,
  // então havendo consumo é seguro agradecer.
  aba.value = 'cardapio'
  confirmarConta.value = false
  if (antiga && paraCentavos(antiga.total) > 0) {
    contaEncerrada.value = true
    sessaoEncerradaId.value = antiga.id
  }
})
const aguardandoPagamento = computed(
  () => sessao.value?.pedidos.filter((p) => p.status === 'aguardando_pagamento') ?? [],
)

function mostrarPix(p: PixInfo | null): void {
  const antes = pix.value?.status
  pix.value = p
  if (p?.status === 'pendente') gravar(chavePix, p.id, 'sessao')
  else gravar(chavePix, '', 'sessao')
  if (p?.status === 'pago' && antes === 'pendente') {
    mostrarAviso('Pagamento confirmado!')
    recarregarEmBreve()
  }
  // Rede de segurança se o SSE cair: consulta o status a cada 5 s.
  if (p?.status === 'pendente') sondagemPix ??= setInterval(() => void atualizarPix(), 5000)
  else if (sondagemPix) {
    clearInterval(sondagemPix)
    sondagemPix = null
  }
}

async function pagarPix(corpo: { valor?: string; pedido_id?: string }): Promise<void> {
  if (pixOcupado.value) return
  pixOcupado.value = true
  pixErro.value = null
  erroChamado.value = null
  try {
    const p = await api<PixInfo>(urlPix('/pix'), {
      method: 'POST',
      json: corpo,
      headers: cabecalhoSessao(),
    })
    confirmarConta.value = false
    enviado.value = null
    mostrarPix(p)
  } catch (e) {
    const msg = e instanceof ErroApi ? e.message : 'Não foi possível gerar o Pix. Tente de novo.'
    if (pix.value) pixErro.value = msg
    else erroChamado.value = msg
  } finally {
    pixOcupado.value = false
  }
}

async function atualizarPix(): Promise<void> {
  if (!pix.value) return
  try {
    mostrarPix(await api<PixInfo>(urlPix(`/${pix.value.id}`), { headers: cabecalhoSessao() }))
  } catch {
    // sem rede: tenta de novo na próxima
  }
}

async function retomarPix(): Promise<void> {
  const id = ler(chavePix, 'sessao')
  if (!id) return
  try {
    const p = await api<PixInfo>(urlPix(`/${id}`), { headers: cabecalhoSessao() })
    if (p.status === 'pendente') mostrarPix(p)
  } catch {
    gravar(chavePix, '', 'sessao')
  }
}

async function simularPix(): Promise<void> {
  if (!pix.value || pixOcupado.value) return
  pixOcupado.value = true
  try {
    mostrarPix(
      await api<PixInfo>(urlPix(`/${pix.value.id}/simular`), {
        method: 'POST',
        headers: cabecalhoSessao(),
      }),
    )
  } catch (e) {
    pixErro.value = e instanceof ErroApi ? e.message : 'Falha ao simular.'
  } finally {
    pixOcupado.value = false
  }
}

function novoPix(): void {
  const p = pix.value
  if (!p) return
  void pagarPix(p.pedido_id ? { pedido_id: p.pedido_id } : { valor: p.valor })
}

function fecharPix(): void {
  pixErro.value = null
  if (sondagemPix) clearInterval(sondagemPix)
  sondagemPix = null
  pix.value = null
}

function pagarParte(): void {
  erroParte.value = null
  const v = paraDecimal(valorParte.value)
  if (!v || paraCentavos(v) <= 0) {
    erroParte.value = 'Digite um valor, por exemplo 25,00.'
    return
  }
  if (paraCentavos(v) > pendenteCentavos.value) {
    erroParte.value = `O máximo é ${formatarReais(deCentavos(pendenteCentavos.value))}.`
    return
  }
  void pagarPix({ valor: v })
}

// --- Cartão online ------------------------------------------------------------------
const cartao = ref<CartaoInfo | null>(null)
const cartaoOcupado = ref(false)
const cartaoErro = ref<string | null>(null)
let sondagemCartao: ReturnType<typeof setInterval> | null = null
let tentativasCartao = 0

async function pagarCartao(corpo: { valor?: string; pedido_id?: string }): Promise<void> {
  if (cartaoOcupado.value) return
  cartaoOcupado.value = true
  erroChamado.value = null
  cartaoErro.value = null
  try {
    const c = await api<CartaoInfo>(urlPix('/cartao'), {
      method: 'POST',
      json: corpo,
      headers: cabecalhoSessao(),
    })
    const destino = checkoutSeguro(c.checkout_url)
    if (!destino) throw new Error('checkout')
    confirmarConta.value = false
    enviado.value = null
    window.location.assign(destino)
  } catch (e) {
    erroChamado.value =
      e instanceof ErroApi ? e.message : 'Não foi possível abrir o pagamento com cartão. Tente de novo.'
  } finally {
    cartaoOcupado.value = false
  }
}

function pararCartao(): void {
  if (sondagemCartao) clearInterval(sondagemCartao)
  sondagemCartao = null
}

async function lerCartao(id: string): Promise<void> {
  try {
    const c = await api<CartaoInfo>(urlPix(`/${id}`), { headers: cabecalhoSessao() })
    const antes = cartao.value?.status
    cartao.value = c
    if (c.status === 'pago') {
      pararCartao()
      if (antes !== 'pago') {
        mostrarAviso('Pagamento confirmado!')
        recarregarEmBreve()
      }
    } else if (c.status !== 'pendente' || ++tentativasCartao > 45) {
      pararCartao()
    }
  } catch (e) {
    if (e instanceof ErroApi && e.status === 404) {
      cartao.value = null
      pararCartao()
    }
  }
}

/** Volta do checkout (`?pagamento=`): acompanha até o provedor confirmar. */
async function acompanharCartao(id: string): Promise<void> {
  const url = new URL(window.location.href)
  url.searchParams.delete('pagamento')
  window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash)
  tentativasCartao = 0
  await lerCartao(id)
  if (cartao.value?.status === 'pendente') sondagemCartao ??= setInterval(() => void lerCartao(id), 4000)
}

async function simularCartao(aprovar: boolean): Promise<void> {
  if (!cartao.value || cartaoOcupado.value) return
  cartaoOcupado.value = true
  try {
    cartao.value = await api<CartaoInfo>(urlPix(`/${cartao.value.id}/simular`), {
      method: 'POST',
      json: { aprovar },
      headers: cabecalhoSessao(),
    })
    if (cartao.value.status === 'pago') {
      pararCartao()
      mostrarAviso('Pagamento confirmado!')
      recarregarEmBreve()
    } else {
      cartaoErro.value = 'Cartão recusado (simulação). Tente de novo ou pague de outro jeito.'
    }
  } catch (e) {
    cartaoErro.value = e instanceof ErroApi ? e.message : 'Falha ao simular.'
  } finally {
    cartaoOcupado.value = false
  }
}

function voltarAoCheckout(): void {
  const destino = checkoutSeguro(cartao.value?.checkout_url ?? null)
  if (destino) window.location.assign(destino)
}

function fecharCartao(): void {
  pararCartao()
  cartao.value = null
  cartaoErro.value = null
}

function irPara(id: string): void {
  categoriaAtiva.value = id
  document.getElementById(`cat-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function adicionar(
  quantidade: string,
  opcoes: { id: string; nome: string; preco_extra: string }[],
  obs: string,
): void {
  if (!produtoAberto.value) return
  carrinho.adicionar(produtoAberto.value, quantidade, opcoes, obs)
  produtoAberto.value = null
  errosItens.value = {}
  erroEnvio.value = null
}

/** Põe de novo no carrinho o que o pedido tinha e ainda dá para pedir. */
function repetir(p: Pedido): void {
  const { itens, fora } = itensParaRepetir(p, porId.value, podePedirProduto)
  for (const i of itens) carrinho.adicionar(i.produto, i.quantidade, i.opcoes, i.observacao)
  if (fora.length) mostrarAviso(`Não deu para repetir: ${fora.join(', ')}. Escolha pelo cardápio.`)
  if (!itens.length) return
  errosItens.value = {}
  erroEnvio.value = null
  aba.value = 'cardapio'
  carrinhoAberto.value = true
}

async function enviar(entrega: DadosEntrega | null = null): Promise<void> {
  if (enviando.value || !carrinho.itens.length) return
  enviando.value = true
  erroEnvio.value = null
  errosItens.value = {}
  const chave = carrinho.chaveDoEnvio()
  try {
    const r = await api<PedidoCriado>(`/publico/${encodeURIComponent(props.token)}/pedidos`, {
      method: 'POST',
      json: entrega
        ? { ...carrinho.corpoDoPedido(), nome_cliente: entrega.nome, entrega }
        : carrinho.corpoDoPedido(),
      headers: { 'Idempotency-Key': chave },
    })
    if (r.sessao_token) {
      gravar(chaveSessao, r.sessao_token)
      conectarEventos() // acompanha o pedido novo deste aparelho
    }
    sessao.value = r.sessao
    enviado.value = r.pedido
    carrinho.limpar()
    carrinhoAberto.value = false
  } catch (e) {
    if (e instanceof ErroApi && e.codigo === 'itens_invalidos') {
      const lista = (e.detalhes.itens ?? []) as ErroItem[]
      const m: Record<string, string> = {}
      for (const it of lista) {
        const item = carrinho.itens[it.indice]
        if (item) m[item.chave] = it.mensagem
      }
      errosItens.value = m
      erroEnvio.value = 'Ajuste os itens marcados e envie de novo.'
    } else if (e instanceof ErroApi && e.status === 0) {
      erroEnvio.value =
        'Sem conexão. Toque em “Enviar pedido” de novo: o pedido não será duplicado.'
    } else if (e instanceof ErroApi && e.codigo === 'pedidos_pausados') {
      erroEnvio.value = e.message
      if (info.value) info.value.loja.pausada_ate = String(e.detalhes.pausada_ate ?? '') || null
    } else if (e instanceof ErroApi) {
      erroEnvio.value = e.message
    } else {
      erroEnvio.value = 'Não foi possível enviar. Tente de novo.'
    }
  } finally {
    enviando.value = false
  }
}

function verConta(): void {
  enviado.value = null
  aba.value = 'conta'
}

onMounted(carregar)
onBeforeUnmount(() => {
  clearInterval(relogio)
  pararCartao()
  fonte?.close()
  if (sondagem) clearInterval(sondagem)
  if (recarga) clearTimeout(recarga)
  if (avisoTimer) clearTimeout(avisoTimer)
  if (sondagemPix) clearInterval(sondagemPix)
})
</script>

<template>
  <div class="cliente" :style="estiloLoja">
    <div v-if="estado === 'carregando'" class="centro" role="status" aria-live="polite">
      <p>Carregando o cardápio…</p>
    </div>

    <div v-else-if="estado === 'erro'" class="centro">
      <h1>{{ erroTela.titulo }}</h1>
      <p>{{ erroTela.texto }}</p>
      <button type="button" @click="carregar">Tentar de novo</button>
    </div>

    <template v-else-if="info && cardapio">
      <header class="loja">
        <img v-if="info.loja.logo_url" :src="info.loja.logo_url" alt="" class="logo" />
        <div>
          <h1>{{ info.loja.nome }}</h1>
          <p class="ponto">{{ info.ponto.identificador }}</p>
        </div>
        <button
          v-if="ehMesa && info.loja.aberta && !contaEncerrada"
          type="button"
          class="chamar"
          :disabled="garcomChamado || chamando === 'garcom'"
          @click="escolhendoMotivo = true"
        >
          {{ garcomChamado ? '✓ Garçom chamado' : '🙋 Chamar garçom' }}
        </button>
        <label v-if="idiomas.length > 1" class="idioma">
          <select :value="idioma" aria-label="Idioma do cardápio / Menu language" @change="trocarIdioma(($event.target as HTMLSelectElement).value)">
            <option v-for="l in idiomas" :key="l" :value="l">{{ NOME_IDIOMA[l] ?? l }}</option>
          </select>
        </label>
      </header>

      <ChamarGarcom
        v-if="escolhendoMotivo && !contaEncerrada"
        :ocupado="chamando === 'garcom'"
        @chamar="chamarGarcom"
        @fechar="escolhendoMotivo = false"
      />

      <main v-if="contaEncerrada" class="encerrada" role="status">
        <p class="icone" aria-hidden="true">✓</p>
        <h2>Conta paga e encerrada</h2>
        <p>Obrigado pela visita!</p>
        <AvaliacaoCartao
          v-if="sessaoEncerradaId"
          :token="token"
          :sessao-id="sessaoEncerradaId"
          :cabecalhos="cabecalhoSessao()"
        />
      </main>

      <template v-else>
      <p v-if="aviso" class="aviso-pronto" role="alert" @click="aviso = null">🔔 {{ aviso }}</p>
      <p v-if="erroChamado" class="erro-chamado" role="alert">⚠ {{ erroChamado }}</p>

      <p v-if="info.loja.indisponivel" class="aviso-fechada" role="status">
        Os pedidos pelo QR Code estão indisponíveis no momento. Chame o atendente para pedir.
      </p>
      <p v-else-if="!info.loja.aberta" class="aviso-fechada" role="status">
        A loja está fechada agora<template v-if="info.loja.aviso_dia"> ({{ info.loja.aviso_dia }})</template>.
        <template v-if="agendavel">Você já pode deixar seu pedido com horário marcado.</template>
        <template v-else>Você pode ver o cardápio, mas os pedidos voltam
        {{ info.loja.abre_em ? quandoAbre(info.loja.abre_em, cardapio?.loja.fuso) : 'no horário de atendimento' }}.</template>
      </p>
      <p v-else-if="pausadaAte" class="aviso-fechada" role="status">
        A cozinha está com muitos pedidos. Você pode ver o cardápio e pedir a partir das
        {{ formatarHora(pausadaAte) }}.
      </p>
      <p v-else-if="boasVindas" class="boas-vindas">
        {{ boasVindas }}
      </p>
      <WifiCartao v-if="info.loja.wifi" :wifi="info.loja.wifi" />
      <p v-if="podePedir && tempoPreparo" class="tempo-preparo">
        ⏱ Preparo agora: cerca de {{ tempoPreparo }} min
      </p>

      <section v-if="cartao" class="cartao-status" role="status" aria-live="polite">
        <template v-if="cartao.status === 'pago'">
          <p>✓ Pagamento de {{ formatarReais(cartao.valor) }} no cartão confirmado.</p>
          <button type="button" @click="fecharCartao">Ok</button>
        </template>
        <template v-else-if="cartao.status === 'pendente'">
          <p>💳 Aguardando a confirmação do cartão ({{ formatarReais(cartao.valor) }})…</p>
          <p v-if="cartaoErro" class="erro-parte" role="alert">{{ cartaoErro }}</p>
          <div class="botoes-cartao">
            <template v-if="cartao.simulavel">
              <button type="button" class="primario" :disabled="cartaoOcupado" @click="simularCartao(true)">
                Simular aprovação (teste)
              </button>
              <button type="button" :disabled="cartaoOcupado" @click="simularCartao(false)">Simular recusa</button>
            </template>
            <button v-else-if="cartao.checkout_url" type="button" @click="voltarAoCheckout">
              Voltar ao pagamento
            </button>
            <button type="button" @click="fecharCartao">Pagar de outro jeito</button>
          </div>
        </template>
        <template v-else>
          <p>O pagamento com cartão não foi concluído. Nada foi cobrado por este link.</p>
          <button type="button" @click="fecharCartao">Ok</button>
        </template>
      </section>

      <nav v-if="sessao?.pedidos.length" class="abas" aria-label="Seções">
        <button
          type="button"
          :aria-pressed="aba === 'cardapio'"
          :class="{ ativa: aba === 'cardapio' }"
          @click="aba = 'cardapio'"
        >
          Cardápio
        </button>
        <button
          type="button"
          :aria-pressed="aba === 'conta'"
          :class="{ ativa: aba === 'conta' }"
          @click="aba = 'conta'"
        >
          {{ ehMesa ? 'Conta da mesa' : 'Meu pedido' }} · {{ formatarReais(sessao.total) }}
        </button>
      </nav>

      <main v-if="aba === 'cardapio'" class="cardapio">
        <div class="barra">
          <input
            v-model="busca"
            type="search"
            placeholder="Buscar no cardápio"
            aria-label="Buscar no cardápio"
          />
          <nav v-if="!busca" class="categorias" aria-label="Categorias">
            <button
              v-for="c in cardapio.categorias"
              :key="c.id"
              type="button"
              :class="{ ativa: categoriaAtiva === c.id }"
              :aria-current="categoriaAtiva === c.id ? 'true' : undefined"
              @click="irPara(c.id)"
            >
              {{ c.nome }}
            </button>
          </nav>
        </div>

        <div v-if="mostraFiltros" class="filtros" role="group" aria-label="Filtrar por restrição">
          <button
            v-for="(nome, f) in FILTROS"
            :key="f"
            type="button"
            :aria-pressed="filtros.includes(f)"
            :class="{ ativa: filtros.includes(f) }"
            @click="alternarFiltro(f)"
          >
            {{ nome }}
          </button>
        </div>

        <section
          v-if="!busca && !filtros.length && destaques.length"
          class="destaques"
          aria-labelledby="t-destaques"
        >
          <h2 id="t-destaques">Destaques</h2>
          <ul>
            <li v-for="p in destaques" :key="p.id">
              <button type="button" class="cartao-destaque" @click="produtoAberto = p">
                <img v-if="p.foto_thumb_url" :src="p.foto_thumb_url" :alt="p.nome" loading="lazy" />
                <span>{{ p.nome }}</span>
                <strong><PrecoProduto :produto="p" /></strong>
              </button>
            </li>
          </ul>
        </section>

        <section
          v-if="!busca && !filtros.length && maisPedidos.length"
          class="destaques"
          aria-labelledby="t-mais-pedidos"
        >
          <h2 id="t-mais-pedidos">Mais pedidos</h2>
          <ul>
            <li v-for="p in maisPedidos" :key="p.id">
              <button type="button" class="cartao-destaque" @click="produtoAberto = p">
                <img v-if="p.foto_thumb_url" :src="p.foto_thumb_url" :alt="p.nome" loading="lazy" />
                <span>{{ p.nome }}</span>
                <strong><PrecoProduto :produto="p" /></strong>
              </button>
            </li>
          </ul>
        </section>

        <p v-if="busca && !categoriasVisiveis.length" class="vazio">
          Nada encontrado para “{{ busca }}”.
        </p>
        <p v-else-if="filtros.length && !categoriasVisiveis.length" class="vazio">
          Nenhum produto com esse filtro.
        </p>

        <section
          v-for="c in categoriasVisiveis"
          :id="`cat-${c.id}`"
          :key="c.id"
          class="categoria"
          :aria-labelledby="`t-${c.id}`"
        >
          <h2 :id="`t-${c.id}`">{{ c.nome }}</h2>
          <p v-if="!c.disponivel_agora && c.horario_disponivel" class="horario">
            Disponível das {{ c.horario_disponivel.inicio }} às {{ c.horario_disponivel.fim }}
          </p>
          <ul class="produtos">
            <li v-for="p in c.produtos" :key="p.id">
              <button
                type="button"
                class="produto"
                :class="{ apagado: !p.disponivel || !c.disponivel_agora }"
                @click="produtoAberto = p"
              >
                <span class="texto">
                  <strong>{{ p.nome }}</strong>
                  <span v-if="p.descricao" class="desc">{{ p.descricao }}</span>
                  <span v-if="textoServe(p)" class="desc">👥 {{ textoServe(p) }}</span>
                  <span v-if="p.alergenos?.length" class="alergenos">
                    {{ rotulos(p.alergenos).join(' · ') }}
                  </span>
                  <span class="preco">
                    <PrecoProduto :produto="p" />
                    <em v-if="p.promocao" class="promocao">🏷 {{ p.promocao }}</em>
                    <em v-if="!p.disponivel" class="selo">Esgotado</em>
                    <em v-else-if="p.restam && Number(p.restam) <= 10" class="selo">
                      Restam {{ p.restam.replace('.', ',') }}
                    </em>
                  </span>
                </span>
                <img
                  v-if="p.foto_thumb_url"
                  :src="p.foto_thumb_url"
                  :alt="p.nome"
                  loading="lazy"
                  width="88"
                  height="88"
                />
              </button>
            </li>
          </ul>
        </section>
      </main>

      <main v-else-if="sessao" class="cardapio">
        <div v-for="p in aguardandoPagamento" :key="p.id" class="aguarda-pix" role="status">
          <span>
            <strong>Pedido {{ String(p.numero).padStart(3, '0') }}</strong> só vai para a cozinha
            depois do pagamento.
          </span>
          <button
            v-if="info.loja.pix"
            type="button"
            class="primario"
            :disabled="pixOcupado"
            @click="pagarPix({ pedido_id: p.id })"
          >
            Pagar {{ formatarReais(p.total) }} com Pix
          </button>
          <button
            v-if="info.loja.cartao_online"
            type="button"
            :class="{ primario: !info.loja.pix }"
            :disabled="cartaoOcupado"
            @click="pagarCartao({ pedido_id: p.id })"
          >
            Pagar com cartão
          </button>
        </div>
        <ContaSessao
          :sessao="sessao"
          :atualizando="atualizando"
          :pode-repetir="podePedir"
          @atualizar="atualizarSessao"
          @repetir="repetir"
        />
        <CupomCampo
          v-if="['aberta', 'conta_solicitada'].includes(sessao.status) && !contaPaga"
          :token="token"
          :sessao="sessao"
          :cabecalhos="cabecalhoSessao()"
          @atualizada="sessao = $event"
        />
        <AvaliacaoCartao
          v-if="sessao.status === 'fechada'"
          :token="token"
          :sessao-id="sessao.id"
          :cabecalhos="cabecalhoSessao()"
        />
        <FidelidadeCartao
          v-if="info.loja.fidelidade && ['aberta', 'conta_solicitada'].includes(sessao.status)"
          :token="token"
          :config="info.loja.fidelidade"
          :sessao="sessao"
          :cabecalhos="cabecalhoSessao()"
          @atualizada="sessao = $event"
        />
        <p v-if="contaPaga" class="conta-paga" role="status">
          ✓ Conta paga. Obrigado! Se quiser, ainda dá para pedir mais pelo cardápio.
        </p>
        <div v-if="ehMesa" class="acoes-conta">
          <button
            type="button"
            :disabled="garcomChamado || chamando === 'garcom'"
            @click="escolhendoMotivo = true"
          >
            {{ garcomChamado ? '✓ Garçom a caminho' : '🙋 Chamar garçom' }}
          </button>
          <button
            type="button"
            class="primario"
            :disabled="contaPaga || contaPedida || paraCentavos(sessao.total) === 0"
            @click="confirmarConta = true"
          >
            {{
              contaPaga
                ? '✓ Conta paga'
                : contaPedida
                  ? '✓ Conta pedida'
                  : paraCentavos(sessao.total_pago) > 0
                    ? `🧾 Pagar o restante (${formatarReais(deCentavos(pendenteCentavos))})`
                    : '🧾 Pedir a conta'
            }}
          </button>
        </div>
        <div
          v-else-if="(info.loja.pix || info.loja.cartao_online) && pendenteCentavos > 0 && !aguardandoPagamento.length"
          class="acoes-conta"
        >
          <button
            v-if="info.loja.pix"
            type="button"
            class="primario"
            :disabled="pixOcupado"
            @click="pagarPix({})"
          >
            Pagar {{ formatarReais(deCentavos(pendenteCentavos)) }} com Pix
          </button>
          <button
            v-if="info.loja.cartao_online"
            type="button"
            :class="{ primario: !info.loja.pix }"
            :disabled="cartaoOcupado"
            @click="pagarCartao({})"
          >
            Pagar {{ formatarReais(deCentavos(pendenteCentavos)) }} com cartão
          </button>
        </div>
      </main>

      <div v-if="confirmarConta && sessao" class="fundo-confirmacao" @click.self="confirmarConta = false">
        <section class="confirmacao" role="dialog" aria-modal="true" aria-labelledby="t-conta">
          <h2 id="t-conta">Pedir a conta</h2>
          <p class="total-conta">{{ formatarReais(deCentavos(pendenteCentavos)) }}</p>
          <p v-if="paraCentavos(sessao.total_pago) > 0" class="nota-conta">
            Total {{ formatarReais(sessao.total) }}, já pago
            {{ formatarReais(sessao.total_pago) }}.
          </p>
          <p v-if="paraCentavos(sessao.taxa_servico) !== 0" class="nota-conta">
            Inclui taxa de serviço de {{ formatarReais(sessao.taxa_servico) }} (opcional: é só
            avisar no pagamento).
          </p>
          <template v-if="info.loja.pix && pendenteCentavos > 0">
            <button
              class="primario"
              type="button"
              :disabled="pixOcupado"
              @click="pagarPix({})"
            >
              Pagar tudo com Pix
            </button>
            <form class="parte" @submit.prevent="pagarParte">
              <label for="valor-parte">Pagar só uma parte</label>
              <div>
                <input
                  id="valor-parte"
                  v-model="valorParte"
                  inputmode="decimal"
                  placeholder="R$ 0,00"
                  autocomplete="off"
                  :aria-invalid="!!erroParte"
                />
                <button type="submit" :disabled="pixOcupado">Pix</button>
              </div>
              <small v-if="erroParte" class="erro-parte" role="alert">{{ erroParte }}</small>
            </form>
          </template>
          <button
            v-if="info.loja.cartao_online && pendenteCentavos > 0"
            :class="{ primario: !info.loja.pix }"
            type="button"
            :disabled="cartaoOcupado"
            @click="pagarCartao({})"
          >
            Pagar tudo com cartão
          </button>
          <p v-if="info.loja.aceita_pagar_no_caixa || !info.loja.pix">
            Ou um atendente traz a conta e você paga com ele ou no caixa.
          </p>
          <button
            v-if="info.loja.aceita_pagar_no_caixa || !info.loja.pix"
            :class="{ primario: !info.loja.pix }"
            type="button"
            :disabled="chamando === 'conta'"
            @click="chamar('conta')"
          >
            {{ chamando === 'conta' ? 'Enviando…' : 'Vou pagar no caixa' }}
          </button>
          <button type="button" @click="confirmarConta = false">Voltar</button>
        </section>
      </div>

      <div v-if="carrinho.itens.length && aba === 'cardapio'" class="barra-carrinho">
        <button class="primario" type="button" @click="carrinhoAberto = true">
          Ver pedido ({{ carrinho.quantidadeItens }}) · {{ formatarReais(carrinho.total) }}
        </button>
      </div>

      <ProdutoFolha
        v-if="produtoAberto"
        :produto="produtoAberto"
        :sugestoes="sugestoesDoAberto"
        :pode-pedir="podePedirProduto(produtoAberto)"
        @fechar="produtoAberto = null"
        @adicionar="adicionar"
        @abrir="produtoAberto = $event"
      />
      <CarrinhoFolha
        v-if="carrinhoAberto"
        :enviando="enviando"
        :erro="erroEnvio"
        :erros-itens="errosItens"
        :pede-nome="!ehMesa"
        :online="online"
        :token="token"
        :so-agendado="!abertaAgora"
        :fuso="cardapio?.loja.fuso"
        @fechar="carrinhoAberto = false"
        @enviar="enviar"
      />

      <div v-if="enviado" class="fundo-confirmacao">
        <section class="confirmacao" role="alertdialog" aria-labelledby="t-enviado">
          <p class="icone" aria-hidden="true">✓</p>
          <h2 id="t-enviado">Pedido {{ String(enviado.numero).padStart(3, '0') }} enviado!</h2>
          <template v-if="enviado.status === 'aguardando_pagamento'">
            <p>Pague para o pedido ir para a cozinha.</p>
            <button
              v-if="info.loja.pix"
              class="primario"
              type="button"
              :disabled="pixOcupado"
              @click="pagarPix({ pedido_id: enviado.id })"
            >
              Pagar {{ formatarReais(online && sessao ? sessao.total : enviado.total) }} com Pix
            </button>
            <button
              v-if="info.loja.cartao_online"
              :class="{ primario: !info.loja.pix }"
              type="button"
              :disabled="cartaoOcupado"
              @click="pagarCartao({ pedido_id: enviado.id })"
            >
              Pagar com cartão
            </button>
          </template>
          <p v-else-if="enviado.status === 'aguardando_confirmacao'">
            {{ online ? 'A loja vai confirmar seu pedido em instantes.' : 'Um atendente vai confirmar seu pedido em instantes.' }}
          </p>
          <p v-else-if="ehMesa">Já está com a equipe. É só aguardar na mesa<template v-if="tempoPreparo">: costuma levar cerca de {{ tempoPreparo }} min</template>.</p>
          <p v-else-if="sessao?.entrega?.agendado_para">
            Pedido marcado para {{ quandoAbre(sessao.entrega.agendado_para, cardapio?.loja.fuso) }}.
          </p>
          <p v-else-if="sessao?.entrega?.modalidade === 'entrega'">
            Já está com a equipe. Previsão de entrega: cerca de
            {{ online?.tempo_entrega_min }} min.
          </p>
          <p v-else-if="sessao?.entrega">
            Já está com a equipe. Fica pronto em cerca de {{ online?.tempo_retirada_min }} min.
          </p>
          <p v-else>Guarde o número: vamos chamar quando estiver pronto.</p>
          <button
            :class="{ primario: enviado.status !== 'aguardando_pagamento' }"
            type="button"
            @click="verConta"
          >
            Acompanhar pedido
          </button>
          <button type="button" @click="enviado = null">Pedir mais</button>
        </section>
      </div>
      </template>
      <PixFolha
        v-if="pix"
        :pix="pix"
        :ocupado="pixOcupado"
        :erro="pixErro"
        @fechar="fecharPix"
        @simular="simularPix"
        @novo="novoPix"
      />
    </template>

    <footer class="rodape-cliente">
      <details>
        <summary>Privacidade</summary>
        <p>
          Não pedimos cadastro nem dados pessoais. O nome é opcional, serve só para chamar você e
          é apagado 30 dias após o fechamento da conta. Os pedidos ficam com a loja para controle
          de vendas.
        </p>
        <p class="links-legais">
          <RouterLink to="/privacidade">Política de privacidade</RouterLink> ·
          <RouterLink to="/termos">Termos de uso</RouterLink>
        </p>
      </details>
      <RodapeMarca discreto />
    </footer>
  </div>
</template>

<style scoped>
.promocao {
  margin-left: 0.5rem;
  font-size: 0.875rem;
  font-style: normal;
  font-weight: 600;
}
.encerrada {
  text-align: center;
  padding: 3rem 1rem;
}
.encerrada .icone {
  font-size: 3rem;
  color: var(--cor-sucesso);
  margin: 0;
}
.encerrada h2 {
  margin: 0.5rem 0;
}
.cliente {
  flex: 1;
  display: flex;
  flex-direction: column;
  max-width: 720px;
  width: 100%;
  margin: 0 auto;
  padding-bottom: 5.5rem;
}
.centro {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 2rem 1rem;
  gap: 0.5rem;
}
.loja {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 1rem;
  background: var(--cor-primaria);
  color: var(--cor-sobre-primaria, #fff);
}
.loja h1 {
  margin: 0;
  font-size: 1.375rem;
}
.ponto {
  margin: 0;
  font-weight: 600;
  opacity: 0.95;
}
.loja > div {
  flex: 1;
}
.chamar {
  background: rgb(255 255 255 / 92%);
  color: var(--cor-texto);
  border: 0;
  font-weight: 600;
  white-space: nowrap;
}
.aviso-pronto {
  margin: 0.75rem 1rem 0;
  padding: 0.75rem 1rem;
  border-radius: var(--raio);
  background: var(--cor-sucesso-fundo);
  color: var(--cor-sucesso);
  font-weight: 700;
  font-size: 1.0625rem;
  cursor: pointer;
}
.erro-chamado {
  margin: 0.75rem 1rem 0;
  color: var(--cor-erro);
  font-weight: 600;
}
.conta-paga {
  margin: 0.75rem 1rem 0;
  padding: 0.6rem 0.8rem;
  border-radius: 8px;
  background: var(--cor-sucesso-fundo);
  color: var(--cor-sucesso);
  font-weight: 600;
}
.acoes-conta {
  display: flex;
  gap: 0.5rem;
  margin: 1rem 0;
}
.acoes-conta button {
  flex: 1;
  min-height: 52px;
}
.total-conta {
  font-size: 2rem;
  font-weight: 800;
  margin: 0;
}
.nota-conta {
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
  margin: 0;
}
.logo {
  width: 56px;
  height: 56px;
  border-radius: 12px;
  object-fit: cover;
  background: var(--cor-fundo);
}
.aviso-fechada,
.tempo-preparo {
  margin: 0;
  padding: 0.5rem 1rem;
  color: var(--cor-texto-suave);
}
.boas-vindas {
  margin: 0.75rem 1rem 0;
  padding: 0.75rem;
  border-radius: var(--raio);
  background: var(--cor-fundo-suave);
}
.aviso-fechada {
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
  font-weight: 600;
}
.abas {
  display: flex;
  gap: 0.5rem;
  padding: 0.75rem 1rem 0;
}
.abas button {
  flex: 1;
}
.ativa {
  background: var(--cor-primaria);
  border-color: var(--cor-primaria);
  color: var(--cor-sobre-primaria, #fff);
  font-weight: 600;
}
.cardapio {
  padding: 0 1rem;
}
.barra {
  position: sticky;
  top: 0;
  z-index: 5;
  background: var(--cor-fundo);
  padding: 0.75rem 0 0.5rem;
}
.barra input {
  width: 100%;
}
.filtros {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin: 0.5rem 0;
}
.filtros button {
  min-height: 44px;
  padding: 0.25rem 0.75rem;
  border-radius: 999px;
  border: 1px solid var(--cor-borda, #dde3ea);
  background: var(--cor-fundo, #fff);
}
.filtros button.ativa {
  background: var(--cor-primaria);
  border-color: var(--cor-primaria);
  color: #fff;
}
.alergenos {
  display: block;
  font-size: 0.8rem;
  color: var(--cor-texto-suave, #5f6b7d);
}
.categorias {
  display: flex;
  gap: 0.5rem;
  overflow-x: auto;
  padding-top: 0.5rem;
  scrollbar-width: none;
}
.categorias button {
  white-space: nowrap;
  border-radius: 999px;
}
.destaques ul {
  list-style: none;
  padding: 0;
  display: flex;
  gap: 0.75rem;
  overflow-x: auto;
}
.cartao-destaque {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.25rem;
  width: 9.5rem;
  padding: 0.5rem;
  text-align: left;
}
.cartao-destaque img {
  width: 100%;
  aspect-ratio: 1;
  object-fit: cover;
  border-radius: 8px;
}
h2 {
  font-size: 1.25rem;
  margin: 1.25rem 0 0.5rem;
}
.categoria {
  scroll-margin-top: 7.5rem;
}
.horario {
  margin: 0 0 0.5rem;
  color: var(--cor-texto-suave);
}
.produtos {
  list-style: none;
  padding: 0;
  margin: 0;
}
.produto {
  display: flex;
  justify-content: space-between;
  gap: 0.75rem;
  width: 100%;
  padding: 0.75rem 0;
  border: 0;
  border-bottom: 1px solid var(--cor-borda);
  border-radius: 0;
  text-align: left;
}
.produto .texto {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.desc {
  color: var(--cor-texto-suave);
  font-size: 0.9375rem;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.preco {
  font-weight: 600;
}
.produto img {
  width: 88px;
  height: 88px;
  object-fit: cover;
  border-radius: 10px;
  flex-shrink: 0;
}
.apagado {
  opacity: 0.6;
}
.selo {
  font-style: normal;
  font-size: 0.8125rem;
  margin-left: 0.5rem;
  padding: 0.125rem 0.5rem;
  border-radius: 999px;
  background: var(--cor-fundo-suave);
  color: var(--cor-texto);
}
.vazio {
  text-align: center;
  color: var(--cor-texto-suave);
  padding: 2rem 0;
}
.barra-carrinho {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  padding: 0.75rem 1rem calc(0.75rem + env(safe-area-inset-bottom));
  background: linear-gradient(transparent, var(--cor-fundo) 30%);
  display: flex;
  justify-content: center;
  z-index: 10;
}
.barra-carrinho button {
  width: 100%;
  max-width: 560px;
  min-height: 52px;
  font-size: 1.0625rem;
}
.fundo-confirmacao {
  position: fixed;
  inset: 0;
  background: rgb(0 0 0 / 45%);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 1rem;
  z-index: 30;
}
.confirmacao {
  background: var(--cor-fundo);
  border-radius: 16px;
  padding: 1.5rem;
  text-align: center;
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  max-width: 360px;
  width: 100%;
}
.confirmacao h2 {
  margin: 0;
}
.icone {
  font-size: 2.5rem;
  margin: 0;
  color: var(--cor-sucesso);
}
.idioma select {
  min-height: var(--toque-min);
}
.cartao-status {
  margin: 0.75rem 1rem;
  padding: 0.75rem 1rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio, 8px);
  background: var(--cor-fundo-suave);
}
.cartao-status p {
  margin: 0 0 0.5rem;
}
.botoes-cartao {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.cartao-status button {
  min-height: var(--toque-min);
}
.aguarda-pix {
  margin-top: 1rem;
  padding: 0.75rem;
  border-radius: var(--raio);
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.aguarda-pix button {
  min-height: var(--toque-min);
}
.parte {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  text-align: left;
}
.parte div {
  display: flex;
  gap: 0.5rem;
}
.parte input {
  flex: 1;
  min-height: var(--toque-min);
}
.parte button {
  min-width: 72px;
}
.erro-parte {
  color: var(--cor-erro);
}
.rodape-cliente {
  margin-top: auto;
  padding: 1rem 1rem 0;
  font-size: 0.8125rem;
  color: var(--cor-texto-suave);
}
.rodape-cliente summary {
  cursor: pointer;
  min-height: var(--toque-min);
  display: flex;
  align-items: center;
}
</style>
