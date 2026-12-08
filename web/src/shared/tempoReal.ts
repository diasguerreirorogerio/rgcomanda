/**
 * Conexão em tempo real da equipe (WebSocket `/api/ws`).
 *
 * - Reconecta sozinha com espera crescente (1 s, 2 s, 4 s… até 15 s).
 * - Token vencido (código 4401): renova pelo cookie e reconecta.
 * - A cada conexão chama `aoConectar`, para a tela recarregar o estado
 *   (avisos perdidos enquanto estava fora nunca deixam a tela desatualizada).
 */
import { onBeforeUnmount, ref, type Ref } from 'vue'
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
}

export type EstadoConexao = 'conectando' | 'conectado' | 'desconectado'

export interface OpcoesTempoReal {
  aoAviso: (a: AvisoEquipe) => void
  aoConectar?: () => void
  /** Para testes. */
  criarSocket?: (url: string) => WebSocket
}

export function urlDoWs(token: string, loc: Location = window.location): string {
  const proto = loc.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${loc.host}/api/ws?token=${encodeURIComponent(token)}`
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
    const ws = (op.criarSocket ?? ((u) => new WebSocket(u)))(urlDoWs(auth.token!))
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
