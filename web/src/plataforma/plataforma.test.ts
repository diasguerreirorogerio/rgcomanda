import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import PlataformaView from './PlataformaView.vue'
import { gerarSlug } from './slug'

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } })

const loja = (extra = {}) => ({
  id: 'l1',
  nome: 'Pão Quente',
  slug: 'pao-quente',
  cnpj: null,
  telefone: null,
  endereco: null,
  plano: 'free',
  ativo: true,
  criado_em: '2026-12-01T12:00:00Z',
  dono: { nome: 'Maria', email: 'maria@x.com' },
  uso: { pedidos_mes: 42, pedidos_mes_anterior: 10, usuarios: 5, pontos: 11 },
  ...extra,
})

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => vi.unstubAllGlobals())

async function montar() {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: PlataformaView }] })
  router.push('/')
  await router.isReady()
  const w = mount(PlataformaView, { global: { plugins: [router] } })
  await flushPromises()
  return w
}

describe('slug', () => {
  it('gera endereço a partir do nome', () => {
    expect(gerarSlug('Padaria São João')).toBe('padaria-sao-joao')
    expect(gerarSlug('  Bar & Lanches 24h! ')).toBe('bar-lanches-24h')
  })
})

describe('plataforma', () => {
  it('lista lojas, cria loja nova com dono e suspende', async () => {
    const chamadas: [string, string | undefined, unknown][] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        if (url.includes('/cobranca') || url.includes('/faturas')) return json({}, 503)
        const corpo = init.body ? JSON.parse(init.body as string) : null
        chamadas.push([url, init.method, corpo])
        if (init.method === 'POST')
          return json(loja({ id: 'l2', nome: corpo.nome, slug: corpo.slug, dono: { nome: corpo.dono_nome, email: corpo.dono_email } }), 201)
        if (init.method === 'PATCH') return json(loja({ id: url.split('/').pop(), ...corpo }))
        return json([loja()])
      }),
    )
    vi.stubGlobal('confirm', () => true)
    const w = await montar()
    expect(w.text()).toContain('Pão Quente')
    expect(w.text()).toContain('42 pedidos este mês')

    await w.get('button.primario').trigger('click')
    await w.get('input[name=nome]').setValue('Bar do Zé')
    await w.get('input[name=nome]').trigger('input')
    expect((w.get('input[name=slug]').element as HTMLInputElement).value).toBe('bar-do-ze')
    await w.get('input[name=dono_nome]').setValue('José')
    await w.get('input[name=dono_email]').setValue('ze@bar.com')
    await w.get('input[name=dono_senha]').setValue('senha-forte-1')
    await w.get('form.nova').trigger('submit')
    await flushPromises()
    const post = chamadas.find((c) => c[1] === 'POST')!
    expect(post[0]).toBe('/api/plataforma/lojas')
    expect(post[2]).toMatchObject({ nome: 'Bar do Zé', slug: 'bar-do-ze', dono_email: 'ze@bar.com', mesas: 10, cardapio_exemplo: true })
    expect(w.text()).toContain('Loja "Bar do Zé" criada')

    const linha = w.findAll('tbody tr').find((tr) => tr.text().includes('pao-quente'))!
    await linha.findAll('button').find((b) => b.text() === 'suspender')!.trigger('click')
    await flushPromises()
    expect(chamadas.at(-1)).toEqual(['/api/plataforma/lojas/l1', 'PATCH', { ativo: false }])
    expect(w.text()).toContain('Suspensa')
  })

  it('edita nome, telefone e endereço da loja', async () => {
    const chamadas: [string, string | undefined, unknown][] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        if (url.includes('/cobranca') || url.includes('/faturas')) return json({}, 503)
        const corpo = init.body ? JSON.parse(init.body as string) : null
        chamadas.push([url, init.method, corpo])
        if (init.method === 'PATCH') return json(loja({ ...corpo, cnpj: corpo.cnpj || null }))
        return json([loja()])
      }),
    )
    const w = await montar()
    await w.get('button[aria-label="Editar dados de Pão Quente"]').trigger('click')
    await w.get('input[name=edit-nome]').setValue('Pão Quente Centro')
    await w.get('input[name=edit-telefone]').setValue('(62) 3333-4444')
    await w.get('input[name=edit-endereco]').setValue('Rua 1, 100')
    await w.get('form.edicao').trigger('submit')
    await flushPromises()
    expect(chamadas.at(-1)).toEqual([
      '/api/plataforma/lojas/l1',
      'PATCH',
      { nome: 'Pão Quente Centro', cnpj: '', telefone: '(62) 3333-4444', endereco: 'Rua 1, 100' },
    ])
    expect(w.find('form.edicao').exists()).toBe(false)
    expect(w.text()).toContain('(62) 3333-4444 · Rua 1, 100')
    expect(w.text()).toContain('Dados de "Pão Quente Centro" salvos')
  })
})

describe('cobrança das lojas', () => {
  it('salva preços e Pix sem devolver segredos e marca fatura paga', async () => {
    const enviados: [string, string | undefined, unknown][] = []
    const cobranca = {
      precos: { free: '0.00', basico: '49.90', pro: '99.90' },
      dia_vencimento: 10,
      tolerancia_dias: 7,
      pix: {
        modo: 'estatico',
        psp: 'efi',
        chave: 'plataforma@x.com',
        nome_recebedor: 'RG',
        cidade: 'Goiania',
        credenciais: {},
        url_webhook: null,
        ativo: true,
      },
      psps: [{ id: 'efi', nome: 'Efí' }],
    }
    const fatura = {
      id: 'f1',
      loja_nome: 'Pão Quente',
      loja_slug: 'pao-quente',
      loja_bloqueada: true,
      competencia: '2026-12-01',
      plano: 'basico',
      valor: '49.90',
      vencimento: '2026-12-10',
      status: 'aberta',
      vencida: true,
      modo: 'estatico',
      pago_em: null,
      pago_manual: false,
    }
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        const corpo = init.body ? JSON.parse(init.body as string) : null
        if (init.method) enviados.push([url, init.method, corpo])
        if (url === '/api/plataforma/cobranca') return json(cobranca)
        if (url.startsWith('/api/plataforma/faturas/f1/pagar')) return json({ ...fatura, status: 'paga' })
        if (url.startsWith('/api/plataforma/faturas')) return json([fatura])
        return json([])
      }),
    )
    vi.stubGlobal('confirm', () => true)
    const w = await montar()
    expect(w.text()).toContain('QR bloqueado')
    expect((w.get('input[name=preco-basico]').element as HTMLInputElement).value).toBe('49,90')

    await w.get('input[name=preco-pro]').setValue('120,50')
    await w.get('form.config').trigger('submit')
    await flushPromises()
    const put = enviados.find(([u, m]) => u === '/api/plataforma/cobranca' && m === 'PUT')!
    expect(put[2]).toMatchObject({
      precos: { free: '0.00', basico: '49.90', pro: '120.50' },
      pix: { modo: 'estatico', chave: 'plataforma@x.com' },
    })

    const marcar = w.findAll('button').find((b) => b.text() === 'marcar paga')!
    await marcar.trigger('click')
    await flushPromises()
    expect(enviados.some(([u, m]) => u === '/api/plataforma/faturas/f1/pagar' && m === 'POST')).toBe(true)
  })
})
