import type { DadosEntrega } from '@/cliente/tipos'
/**
 * Estado do salão para o atendente: mapa de mesas, chamados e pedidos que
 * pedem ação (aguardando confirmação e prontos). O layout mantém o WebSocket e
 * chama `recarregarEmBreve` a cada aviso; as telas só leem daqui.
 */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import type { Pedido, Sessao } from '@/cliente/tipos'
import type { AvisoEquipe } from '@/shared/tempoReal'

export type Situacao = 'livre' | 'reservada' | 'ocupada' | 'conta' | 'chamado'

export interface SessaoResumo {
  id: string
  status: string
  aberta_em: string
  nome_cliente: string | null
  pessoas: number | null
  nota_interna?: string | null
  ultimo_pedido_em?: string
  total: string
  total_pago: string
  parada: boolean
  chamados: string[]
  aguardando: number
  prontos: number
  entrega?: DadosEntrega | null
  garcom?: { id: string; nome: string } | null
}

export interface Mesa {
  id: string
  tipo: 'mesa' | 'balcao' | 'totem' | 'online'
  identificador: string
  /** Parte da casa ("Varanda"); vazio = sem ambiente. */
  ambiente?: string | null
  /** Quantas pessoas cabem; vazio = não informado. */
  lugares?: number | null
  situacao: Situacao
  sessoes: SessaoResumo[]
  reserva?: { id: string; nome: string; pessoas: number; inicio: string; status: string } | null
}

/** Livres onde cabem `n` pessoas, da menor para a maior (sem gastar mesa grande à toa). */
export function mesasPara(mesas: Mesa[], n: number): Mesa[] {
  return mesas
    .filter((m) => !m.sessoes.length && (m.lugares ?? 0) >= n)
    .sort((a, b) => a.lugares! - b.lugares!)
}

export interface PontoRef {
  id: string
  tipo: string
  identificador: string
}

export interface Chamado {
  id: string
  tipo: 'garcom' | 'conta'
  motivo?: string | null
  sessao_id: string
  ponto: { tipo: string; identificador: string }
  criado_em: string
}

export interface PedidoSalao extends Pedido {
  sessao_id: string
  pronto_em: string | null
  ponto: PontoRef
}

export interface SessaoDetalhe extends Sessao {
  pessoas: number | null
  nota_interna?: string | null
  aberta_em: string
  ponto: PontoRef
  garcom?: { id: string; nome: string } | null
}

export const SEM_PEDIR_MIN = 30

/** Minutos sem pedido novo, só quando já vale passar na mesa; senão, null. */
export function semPedirHa(s: SessaoResumo | undefined, agora: number): number | null {
  if (!s?.ultimo_pedido_em || s.status !== 'aberta' || s.parada) return null
  const min = Math.floor((agora - new Date(s.ultimo_pedido_em).getTime()) / 60_000)
  return min >= SEM_PEDIR_MIN ? min : null
}

/** Texto da situação: o status nunca depende só da cor. */
export const ROTULO_SITUACAO: Record<Situacao, string> = {
  livre: 'Livre',
  reservada: 'Reservada',
  ocupada: 'Ocupada',
  conta: 'Conta pedida',
  chamado: 'Chamando',
}

export const ICONE_SITUACAO: Record<Situacao, string> = {
  livre: '○',
  reservada: '📅',
  ocupada: '●',
  conta: '🧾',
  chamado: '🙋',
}

export const ROTULO_STATUS_PEDIDO: Record<string, string> = {
  aguardando_confirmacao: 'Aguardando confirmação',
  recebido: 'Recebido',
  em_preparo: 'Em preparo',
  pronto: 'Pronto',
  entregue: 'Entregue',
  cancelado: 'Cancelado',
}

export const numeroPedido = (n: number): string => String(n).padStart(3, '0')

/** Soma do valor em aberto (total − pago) das sessões de um ponto, como string decimal. */
export function valorEmAberto(m: Mesa): number {
  return m.sessoes.reduce((s, x) => s + Number(x.total), 0)
}

/** Mesas que pedem atenção primeiro; depois a ordem natural do identificador. */
export function ordenarMesas(mesas: Mesa[]): Mesa[] {
  const peso: Record<Situacao, number> = { chamado: 0, conta: 1, ocupada: 2, reservada: 3, livre: 4 }
  const precisa = (m: Mesa) => m.sessoes.some((s) => s.aguardando > 0 || s.prontos > 0)
  return [...mesas].sort(
    (a, b) =>
      Number(precisa(b)) - Number(precisa(a)) ||
      peso[a.situacao] - peso[b.situacao] ||
      a.identificador.localeCompare(b.identificador, 'pt-BR', { numeric: true }),
  )
}

/** Avisos que pedem alguém indo ao salão agora (som e vibração). */
export function avisoChama(a: AvisoEquipe): boolean {
  return (
    a.tipo === 'chamado.criado' ||
    (a.tipo === 'pedido.criado' && a.status === 'aguardando_confirmacao') ||
    (a.tipo.startsWith('pedido.') && a.status === 'pronto')
  )
}

export function mensagemDeErro(e: unknown, padrao = 'Não foi possível concluir.'): string {
  return e instanceof ErroApi ? e.message : padrao
}

export const useSalao = defineStore('salao', () => {
  const mesas = ref<Mesa[]>([])
  const chamados = ref<Chamado[]>([])
  const pedidos = ref<PedidoSalao[]>([])
  const erro = ref<string | null>(null)
  const carregado = ref(false)
  /** Aumenta a cada aviso do tempo real: telas abertas recarregam o que mostram. */
  const versao = ref(0)

  async function carregar(): Promise<void> {
    try {
      const [m, c, p] = await Promise.all([
        api<Mesa[]>('/atendente/mesas'),
        api<Chamado[]>('/atendente/chamados'),
        api<PedidoSalao[]>('/atendente/pedidos'),
      ])
      mesas.value = m
      chamados.value = c
      pedidos.value = p
      erro.value = null
      carregado.value = true
    } catch (e) {
      erro.value = mensagemDeErro(e, 'Não foi possível carregar.')
    }
  }

  let recarga: ReturnType<typeof setTimeout> | null = null
  function recarregarEmBreve(): void {
    versao.value++
    recarga ??= setTimeout(() => {
      recarga = null
      void carregar()
    }, 150)
  }

  function parar(): void {
    if (recarga) clearTimeout(recarga)
    recarga = null
  }

  const aguardando = computed(() =>
    pedidos.value.filter((p) => p.status === 'aguardando_confirmacao'),
  )
  const prontos = computed(() => pedidos.value.filter((p) => p.status === 'pronto'))
  const totalAvisos = computed(
    () => aguardando.value.length + chamados.value.length + prontos.value.length,
  )

  return {
    mesas,
    chamados,
    pedidos,
    erro,
    carregado,
    versao,
    aguardando,
    prontos,
    totalAvisos,
    carregar,
    recarregarEmBreve,
    parar,
  }
})
