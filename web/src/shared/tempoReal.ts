/**
 * Conexão em tempo real da equipe (WebSocket `/api/ws`).
 *
 * - Reconecta sozinha com espera crescente (1 s, 2 s, 4 s… até 15 s).
 * - Token vencido (código 4401): renova pelo cookie e reconecta.
 * - A cada conexão chama `aoConectar`, para a tela recarregar o estado
 *   (avisos perdidos enquanto estava fora nunca deixam a tela desatualizada).
 */
import { onBeforeUnmount, ref, type Ref } from 'vue'
import { api } from './api'
import { useAuth } from './auth'

export interface AvisoEquipe {
  tipo: string
  pedido_id?: string
  sessao_id?: string
  ponto_id?: string
  status?: string
  numero?: number
  chamado?: string
  identificador?: string
  /** estoque.baixo */
  nome?: string
  saldo?: string
  unidade?: string
}

export type EstadoConexao = 'conectando' | 'conectado' | 'desconectado'

export interface OpcoesTempoReal {
  aoAviso: (a: AvisoEquipe) => void
  aoConectar?: () => void
  /** Para testes. */
  criarSocket?: (url: string) => WebSocket
  /** Para testes: troca o token de acesso por um ticket de uso único. */
  obterTicket?: () => Promise<string>
}

/** O token nunca vai na URL: a API troca o token por um ticket de 30 s e uso único. */
export function urlDoWs(ticket: string, loc: Location = window.location): string {
  const proto = loc.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${loc.host}/api/ws?ticket=${encodeURIComponent(ticket)}`
}

async function ticketPadrao(): Promise<string> {
  return (await api<{ ticket: string }>('/ws/ticket', { method: 'POST' })).ticket
}

export function esperaParaTentativa(n: number): number {
  return Math.min(15_000, 1000 * 2 ** Math.max(0, n))
}

export function useTempoReal(op: OpcoesTempoReal): { estado: Ref<EstadoConexao>; parar: () => void } {
  const auth = useAuth()
  const estado = ref<EstadoConexao>('conectando')
  let socket: WebSocket | null = null
  let tentativas = 0
  let timer: ReturnType<typeof setTimeout> | null = null
  let parado = false

  async function conectar(): Promise<void> {
    if (parado) return
    estado.value = 'conectando'
    if (!auth.token && !(await auth.renovar())) {
      estado.value = 'desconectado'
      return agendar()
    }
    let ticket: string
    try {
      ticket = await (op.obterTicket ?? ticketPadrao)()
    } catch {
      estado.value = 'desconectado'
      return agendar()
    }
    if (parado) return
    const ws = (op.criarSocket ?? ((u) => new WebSocket(u)))(urlDoWs(ticket))
    socket = ws
    ws.onmessage = (e) => {
      let msg: AvisoEquipe
      try {
        msg = JSON.parse(String(e.data))
      } catch {
        return
      }
      if (msg.tipo === 'conectado') {
        tentativas = 0
        estado.value = 'conectado'
        op.aoConectar?.()
      } else if (msg.tipo !== 'ping') {
        op.aoAviso(msg)
      }
    }
    ws.onclose = async (e) => {
      if (socket !== ws) return
      socket = null
      if (parado) return
      estado.value = 'desconectado'
      if (e.code === 4401) {
        // Token vencido ou inválido: renova antes de tentar de novo.
        await auth.renovar()
      }
      agendar()
    }
  }

  function agendar(): void {
    if (parado || timer) return
    const espera = esperaParaTentativa(tentativas++)
    timer = setTimeout(() => {
      timer = null
      void conectar()
    }, espera)
  }

  function parar(): void {
    parado = true
    if (timer) clearTimeout(timer)
    timer = null
    const s = socket
    socket = null
    s?.close()
  }

  void conectar()
  onBeforeUnmount(parar)
  return { estado, parar }
}
