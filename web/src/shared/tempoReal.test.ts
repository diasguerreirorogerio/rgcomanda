import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { useAuth } from './auth'
import { esperaParaTentativa, urlDoWs, useTempoReal, type AvisoEquipe } from './tempoReal'

class SocketFalso {
  static todos: SocketFalso[] = []
  onmessage: ((e: { data: string }) => void) | null = null
  onclose: ((e: { code: number }) => void) | null = null
  fechado = false
  constructor(public url: string) {
    SocketFalso.todos.push(this)
  }
  enviar(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) })
  }
  close() {
    this.fechado = true
  }
}

function montar(aoAviso: (a: AvisoEquipe) => void, aoConectar: () => void) {
  let api: ReturnType<typeof useTempoReal> | null = null
  const C = defineComponent({
    setup() {
      api = useTempoReal({
        aoAviso,
        aoConectar,
        criarSocket: (u) => new SocketFalso(u) as unknown as WebSocket,
        obterTicket: async () => useAuth().token ?? '',
      })
      return () => h('div')
    },
  })
  const w = mount(C)
  return { w, api: api! }
}

beforeEach(() => {
  setActivePinia(createPinia())
  SocketFalso.todos = []
  vi.useFakeTimers()
})
afterEach(() => vi.useRealTimers())

describe('tempo real da equipe', () => {
  it('monta a URL com ws/wss', () => {
    expect(urlDoWs('a b', { protocol: 'https:', host: 'x.com' } as Location)).toBe(
      'wss://x.com/api/ws?ticket=a%20b',
    )
    expect(urlDoWs('t', { protocol: 'http:', host: 'localhost:5173' } as Location)).toBe(
      'ws://localhost:5173/api/ws?ticket=t',
    )
  })

  it('espera cresce até 15 s', () => {
    expect([0, 1, 2, 3, 4, 10].map(esperaParaTentativa)).toEqual([
      1000, 2000, 4000, 8000, 15000, 15000,
    ])
  })

  it('recarrega ao conectar, repassa avisos e ignora ping', async () => {
    useAuth().token = 'tok'
    const avisos: AvisoEquipe[] = []
    const conectou = vi.fn()
    const { api, w } = montar((a) => avisos.push(a), conectou)
    await vi.waitFor(() => expect(SocketFalso.todos).toHaveLength(1))
    const s = SocketFalso.todos[0]
    expect(s.url).toContain('ticket=tok')
    s.enviar({ tipo: 'conectado', perfil: 'cozinha' })
    expect(api.estado.value).toBe('conectado')
    expect(conectou).toHaveBeenCalledOnce()
    s.enviar({ tipo: 'ping' })
    s.enviar({ tipo: 'pedido.criado', pedido_id: 'p1' })
    expect(avisos).toEqual([{ tipo: 'pedido.criado', pedido_id: 'p1' }])
    w.unmount()
    expect(s.fechado).toBe(true)
  })

  it('token vencido: renova e reconecta', async () => {
    const auth = useAuth()
    auth.token = 'velho'
    const renovar = vi.spyOn(auth, 'renovar').mockImplementation(async () => {
      auth.token = 'novo'
      return true
    })
    const { api } = montar(() => {}, () => {})
    await vi.waitFor(() => expect(SocketFalso.todos).toHaveLength(1))
    SocketFalso.todos[0].onclose?.({ code: 4401 })
    await vi.waitFor(() => expect(renovar).toHaveBeenCalled())
    expect(api.estado.value).toBe('desconectado')
    await vi.advanceTimersByTimeAsync(1000)
    expect(SocketFalso.todos).toHaveLength(2)
    expect(SocketFalso.todos[1].url).toContain('ticket=novo')
  })

  it('queda de rede: tenta de novo com espera crescente', async () => {
    useAuth().token = 'tok'
    montar(() => {}, () => {})
    await vi.waitFor(() => expect(SocketFalso.todos).toHaveLength(1))
    SocketFalso.todos[0].onclose?.({ code: 1006 })
    await vi.advanceTimersByTimeAsync(999)
    expect(SocketFalso.todos).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(SocketFalso.todos).toHaveLength(2)
    SocketFalso.todos[1].onclose?.({ code: 1006 })
    await vi.advanceTimersByTimeAsync(1999)
    expect(SocketFalso.todos).toHaveLength(2)
    await vi.advanceTimersByTimeAsync(1)
    expect(SocketFalso.todos).toHaveLength(3)
  })
})
