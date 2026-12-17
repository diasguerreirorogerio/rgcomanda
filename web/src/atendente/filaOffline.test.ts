import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cardapioGuardado, guardarCardapio, useFilaOffline } from './filaOffline'

const json = (c: unknown, status = 200) => new Response(JSON.stringify(c), { status })

describe('fila de pedidos sem internet', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
  })
  afterEach(() => vi.unstubAllGlobals())

  it('guarda no aparelho e não repete a mesma chave', () => {
    const fila = useFilaOffline()
    fila.guardar({ id: 'k1', url: '/atendente/pontos/p1/pedidos', corpo: { itens: [] }, rotulo: 'Mesa 1 · 1 item' })
    fila.guardar({ id: 'k1', url: '/atendente/pontos/p1/pedidos', corpo: { itens: [] }, rotulo: 'Mesa 1 · 1 item' })
    expect(fila.pendentes).toHaveLength(1)
    setActivePinia(createPinia())
    expect(useFilaOffline().pendentes).toHaveLength(1)
  })

  it('reenvia com a mesma Idempotency-Key e tira da fila', async () => {
    const fetchFalso = vi.fn().mockResolvedValue(json({ pedido: { numero: 1 } }, 201))
    vi.stubGlobal('fetch', fetchFalso)
    const fila = useFilaOffline()
    fila.guardar({ id: 'chave-a', url: '/atendente/pontos/p1/pedidos', corpo: { itens: [1] }, rotulo: 'Mesa 1' })
    expect(await fila.enviarPendentes()).toBe(1)
    expect(fila.itens).toHaveLength(0)
    const [url, init] = fetchFalso.mock.calls[0]
    expect(url).toBe('/api/atendente/pontos/p1/pedidos')
    expect((init.headers as Record<string, string>)['Idempotency-Key']).toBe('chave-a')
  })

  it('sem conexão para e mantém tudo na fila', async () => {
    const fetchFalso = vi.fn().mockRejectedValue(new TypeError('offline'))
    vi.stubGlobal('fetch', fetchFalso)
    const fila = useFilaOffline()
    fila.guardar({ id: 'a', url: '/x', corpo: {}, rotulo: 'A' })
    fila.guardar({ id: 'b', url: '/x', corpo: {}, rotulo: 'B' })
    expect(await fila.enviarPendentes()).toBe(0)
    expect(fetchFalso).toHaveBeenCalledTimes(1)
    expect(fila.pendentes).toHaveLength(2)
  })

  it('pedido recusado pela API vai para recusados e pode ser descartado', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(json({ erro: 'sessao_fechada', mensagem: 'A conta já foi fechada.' }, 409)),
    )
    const fila = useFilaOffline()
    fila.guardar({ id: 'a', url: '/x', corpo: {}, rotulo: 'Mesa 2' })
    await fila.enviarPendentes()
    expect(fila.pendentes).toHaveLength(0)
    expect(fila.recusados[0].erro).toBe('A conta já foi fechada.')
    fila.descartar('a')
    expect(fila.itens).toHaveLength(0)
  })

  it('guarda a última cópia do cardápio', () => {
    guardarCardapio({ categorias: [{ id: 'c1' }] })
    expect(cardapioGuardado<{ categorias: unknown[] }>()?.categorias).toHaveLength(1)
  })
})
