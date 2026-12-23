/** Regras de exibição do painel da cozinha (testáveis sem a tela). */

export interface ItemPainel {
  id: string
  nome: string
  quantidade: string
  unidade: 'un' | 'kg'
  adicionais: string[]
  observacao: string | null
  setor_preparo: string
}

export interface PedidoPainel {
  id: string
  numero: number
  status: 'recebido' | 'em_preparo' | 'pronto'
  origem: string
  ponto: { tipo: string; identificador: string }
  nome_cliente: string | null
  /** O salão pediu pressa. */
  urgente?: boolean
  /** Pedido online: entrega ou retirada (a cozinha só vê o bairro). */
  entrega?: {
    modalidade: 'entrega' | 'retirada'
    bairro: string | null
    /** Pedido com hora marcada: entra na fila em `preparar_em`. */
    agendado_para?: string | null
    preparar_em?: string | null
  } | null
  observacao: string | null
  criado_em: string
  preparo_em: string | null
  pronto_em: string | null
  setores: string[]
  itens: ItemPainel[]
}

/** Agendado que ainda não chegou na hora de preparar (e ninguém começou). */
export function esperaHora(p: PedidoPainel, agora: number): boolean {
  const em = p.entrega?.preparar_em
  return p.status === 'recebido' && !!em && new Date(em).getTime() > agora
}

/** Desde quando o pedido está na fila: o agendado só conta da hora de preparar. */
export function naFilaDesde(p: PedidoPainel): string {
  const em = p.entrega?.preparar_em
  return em && new Date(em).getTime() > new Date(p.criado_em).getTime() ? em : p.criado_em
}

/** Urgentes primeiro; no mais, a ordem de chegada. Pronto não muda de lugar. */
export function ordenarFila(pedidos: PedidoPainel[]): PedidoPainel[] {
  const peso = (p: PedidoPainel) => (p.urgente && p.status !== 'pronto' ? 0 : 1)
  return [...pedidos].sort((a, b) => peso(a) - peso(b))
}

export interface RespostaPainel {
  pedidos: PedidoPainel[]
  alerta_amarelo_min: number
  alerta_vermelho_min: number
  setores: string[]
  agora: string
  /** Impressoras térmicas ativas (agente local). */
  impressoras?: number
  /** Pedidos do cliente pausados até esta hora. */
  pausada_ate?: string | null
}

export interface LinhaPreparo {
  chave: string
  nome: string
  adicionais: string[]
  observacao: string | null
  quantidade: number
  unidade: 'un' | 'kg'
}

/** Tudo o que falta preparar, somando os pedidos: "5× Burger, 2× Burger com Bacon". */
export function aPreparar(pedidos: PedidoPainel[]): LinhaPreparo[] {
  const linhas = new Map<string, LinhaPreparo>()
  for (const p of pedidos) {
    if (p.status === 'pronto') continue
    for (const i of p.itens) {
      const adicionais = [...i.adicionais].sort()
      const observacao = i.observacao?.trim() || null
      const chave = JSON.stringify([i.nome, i.unidade, adicionais, observacao])
      const linha = linhas.get(chave)
      if (linha) linha.quantidade += Number(i.quantidade)
      else
        linhas.set(chave, {
          chave,
          nome: i.nome,
          adicionais,
          observacao,
          quantidade: Number(i.quantidade),
          unidade: i.unidade,
        })
    }
  }
  return [...linhas.values()].sort(
    (a, b) => b.quantidade - a.quantidade || a.nome.localeCompare(b.nome, 'pt-BR'),
  )
}

export const COLUNAS = [
  { status: 'recebido', titulo: 'Recebido' },
  { status: 'em_preparo', titulo: 'Em preparo' },
  { status: 'pronto', titulo: 'Pronto' },
] as const

export const NOME_SETOR: Record<string, string> = {
  cozinha: 'Cozinha',
  chapa: 'Chapa',
  bar: 'Bar',
  balcao: 'Balcão',
}

/** Próximo passo pelo toque no cartão. */
export const AVANCO: Record<string, { para: string; rotulo: string }> = {
  recebido: { para: 'em_preparo', rotulo: 'Iniciar preparo' },
  em_preparo: { para: 'pronto', rotulo: 'Marcar pronto' },
}

export const VOLTA: Record<string, string> = { em_preparo: 'recebido', pronto: 'em_preparo' }

export function minutosDesde(iso: string, agora: number): number {
  return Math.max(0, Math.floor((agora - new Date(iso).getTime()) / 60_000))
}

export type Alerta = 'normal' | 'atencao' | 'atrasado'

/** Amarelo após X min e vermelho após Y min (config da loja). Pronto não alerta. */
export function alertaDoPedido(
  p: PedidoPainel,
  agora: number,
  amareloMin: number,
  vermelhoMin: number,
): Alerta {
  if (p.status === 'pronto') return 'normal'
  const min = minutosDesde(naFilaDesde(p), agora)
  if (min >= vermelhoMin) return 'atrasado'
  if (min >= amareloMin) return 'atencao'
  return 'normal'
}

export function textoTempo(min: number): string {
  if (min < 1) return 'agora'
  if (min < 60) return `${min} min`
  const h = Math.floor(min / 60)
  return `${h} h ${String(min % 60).padStart(2, '0')} min`
}

/** "agora" ou "há 12 min". */
export function haQuanto(min: number): string {
  return min < 1 ? 'agora' : `há ${textoTempo(min)}`
}

export function formatarQtd(i: Pick<ItemPainel, 'quantidade' | 'unidade'>): string {
  if (i.unidade === 'kg') return `${i.quantidade.replace(/\.?0+$/, '').replace('.', ',')} kg`
  return `${Number(i.quantidade)}×`
}

/** Toca um bipe curto (Web Audio; precisa de um toque do usuário antes). */
export function bipe(ctx: AudioContext): void {
  const agora = ctx.currentTime
  for (const [i, freq] of [880, 1320].entries()) {
    const osc = ctx.createOscillator()
    const ganho = ctx.createGain()
    osc.frequency.value = freq
    ganho.gain.setValueAtTime(0.0001, agora + i * 0.18)
    ganho.gain.exponentialRampToValueAtTime(0.4, agora + i * 0.18 + 0.02)
    ganho.gain.exponentialRampToValueAtTime(0.0001, agora + i * 0.18 + 0.16)
    osc.connect(ganho).connect(ctx.destination)
    osc.start(agora + i * 0.18)
    osc.stop(agora + i * 0.18 + 0.17)
  }
}
