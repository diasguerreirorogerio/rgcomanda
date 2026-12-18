import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { useAuth } from '@/shared/auth'
import AvaliacoesView from './AvaliacoesView.vue'
import IntegracoesView from './IntegracoesView.vue'
import RedeView from './RedeView.vue'
import VendasView from './VendasView.vue'

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } })

type Chamada = { url: string; method: string; corpo: unknown }
let chamadas: Chamada[] = []

function servidor(rotas: Record<string, (c: Chamada) => unknown>) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const c = { url, method: init.method ?? 'GET', corpo: init.body ? JSON.parse(String(init.body)) : null }
      chamadas.push(c)
      const chave = `${c.method} ${url.split('?')[0]}`
      const h = rotas[chave]
      if (!h) return json({ erro: 'nao_encontrado', mensagem: 'Não encontrado.' }, 404)
      const r = h(c)
      return r instanceof Response ? r : json(r)
    }),
  )
}

const produtos = [
  { id: 'p1', categoria_id: 'c1', nome: 'X-Burguer', preco: '20.00' },
  { id: 'p2', categoria_id: 'c2', nome: 'Refrigerante', preco: '6.00' },
  { id: 'p3', categoria_id: 'c1', nome: 'Combo Burguer', preco: '23.00' },
]
const categorias = [
  { id: 'c1', nome: 'Lanches' },
  { id: 'c2', nome: 'Bebidas' },
]

beforeEach(() => {
  setActivePinia(createPinia())
  chamadas = []
})
afterEach(() => vi.unstubAllGlobals())

describe('promoções, cupons e combos', () => {
  it('cria cupom, salva combo e mostra a promoção ativa', async () => {
    const cupons: unknown[] = []
    servidor({
      'GET /api/admin/produtos': () => produtos,
      'GET /api/admin/categorias': () => categorias,
      'GET /api/admin/promocoes': () => [
        {
          id: 'pr1',
          nome: 'Happy hour',
          tipo: 'percentual',
          valor: '20.00',
          produtos: [],
          categorias: ['c2'],
          horario: { inicio: '17:00', fim: '19:00' },
          valida_de: null,
          valida_ate: null,
          ativo: true,
        },
      ],
      'GET /api/admin/cupons': () => cupons,
      'POST /api/admin/cupons': (c) => {
        cupons.push({ id: 'k1', usos: 0, ...(c.corpo as object) })
        return cupons[0]
      },
      'GET /api/admin/combos': () => [],
      'GET /api/admin/produtos/p3/combo': () => ({ itens: [] }),
      'PUT /api/admin/produtos/p3/combo': () => ({ itens: [] }),
    })
    const w = mount(VendasView)
    await flushPromises()
    expect(w.text()).toContain('Happy hour')
    expect(w.text()).toContain('20,00% off · Bebidas · 17:00 às 19:00')

    const f = w.find('form.novo-cupom')
    await f.find('input[placeholder="BEMVINDO10"]').setValue('BEMVINDO10')
    const inputs = f.findAll('input')
    await inputs[2].setValue('10')
    await f.trigger('submit')
    await flushPromises()
    const post = chamadas.find((c) => c.method === 'POST')!
    expect(post.corpo).toMatchObject({ codigo: 'BEMVINDO10', tipo: 'percentual', valor: '10.00', pedido_minimo: '0.00' })
    expect(w.text()).toContain('BEMVINDO10')

    const combo = w.findAll('section.cartao')[2]
    await combo.find('select').setValue('p3')
    await flushPromises()
    const incluir = combo.find('select[aria-label="Incluir produto no combo"]')
    await incluir.setValue('p1')
    await combo.findAll('button').find((b) => b.text() === 'Incluir')!.trigger('click')
    await incluir.setValue('p2')
    await combo.findAll('button').find((b) => b.text() === 'Incluir')!.trigger('click')
    expect(combo.text()).toMatch(/Separados custariam R\$\s26,00/)
    await combo.findAll('button').find((b) => b.text() === 'Salvar combo')!.trigger('click')
    await flushPromises()
    const put = chamadas.find((c) => c.method === 'PUT')!
    expect(put.corpo).toEqual({
      itens: [
        { produto_id: 'p1', quantidade: '1' },
        { produto_id: 'p2', quantidade: '1' },
      ],
    })
  })
})

describe('avaliações', () => {
  it('mostra a média e filtra por nota', async () => {
    servidor({
      'GET /api/admin/avaliacoes': () => ({
        de: '2026-12-01',
        ate: '2026-12-17',
        resumo: { total: 2, media: 4.5, por_nota: { '1': 0, '2': 0, '3': 0, '4': 1, '5': 1 } },
        avaliacoes: [
          { id: 'a1', nota: 5, comentario: 'Pão quentinho', ponto: 'Mesa 03', criado_em: '2026-12-17T15:00:00Z' },
        ],
      }),
    })
    const w = mount(AvaliacoesView)
    await flushPromises()
    expect(w.text()).toContain('4,5')
    expect(w.text()).toContain('Pão quentinho')
    await w.find('select').setValue('5')
    await w.find('form').trigger('submit')
    await flushPromises()
    expect(chamadas.at(-1)!.url).toContain('nota=5')
  })
})

describe('filiais', () => {
  it('soma a rede e entra em outra loja sem novo login', async () => {
    const auth = useAuth()
    auth.aplicarToken({
      access_token: 't1',
      expira_em: '2026-12-18T00:00:00Z',
      usuario: { id: 'u1', nome: 'Dono', email: 'd@x', perfil: 'dono', loja: { id: 'l1', nome: 'Centro', slug: 'centro', cor_primaria: '#000', logo_url: null } },
    })
    const resumo = { vendas: '100.00', pedidos: 4, contas_fechadas: 3, ticket_medio: '33.33', itens_cancelados: 0, valor_cancelado: '0.00' }
    servidor({
      'GET /api/admin/rede': () => ({
        id: 'r1',
        nome: 'Padarias Silva',
        lojas: [
          { id: 'l1', nome: 'Centro', slug: 'centro', ativo: true },
          { id: 'l2', nome: 'Bairro', slug: 'bairro', ativo: true },
        ],
      }),
      'GET /api/admin/rede/relatorio': () => ({
        de: '2026-12-01',
        ate: '2026-12-17',
        total: { ...resumo, vendas: '250.00' },
        lojas: [
          { loja: { id: 'l1', nome: 'Centro' }, ...resumo },
          { loja: { id: 'l2', nome: 'Bairro' }, ...resumo, vendas: '150.00' },
        ],
      }),
      'POST /api/admin/rede/entrar/l2': () => ({
        access_token: 't2',
        expira_em: '2026-12-18T00:00:00Z',
        usuario: { id: 'u1', nome: 'Dono', email: 'd@x', perfil: 'dono', loja: { id: 'l2', nome: 'Bairro', slug: 'bairro', cor_primaria: '#000', logo_url: null } },
      }),
    })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', component: RedeView },
        { path: '/admin', name: 'admin', component: { template: '<p>início</p>' } },
      ],
    })
    await router.push('/')
    const w = mount(RedeView, { global: { plugins: [router] } })
    await flushPromises()
    expect(w.text()).toContain('Padarias Silva')
    expect(w.text()).toMatch(/R\$\s250,00/)
    expect(w.text()).toContain('você está aqui')
    await w.find('button.link').trigger('click')
    await flushPromises()
    expect(auth.token).toBe('t2')
    expect(auth.usuario?.loja?.nome).toBe('Bairro')
    expect(router.currentRoute.value.name).toBe('admin')
  })

  it('loja sem rede explica como juntar', async () => {
    servidor({})
    const w = mount(RedeView, { global: { stubs: { RouterLink: true } } })
    await flushPromises()
    expect(w.text()).toContain('não faz parte de uma rede')
  })
})

describe('integrações', () => {
  it('liga a maquininha e mostra o token só uma vez', async () => {
    servidor({
      'GET /api/admin/fiscal': () => ({
        ativo: false,
        provedor: 'fake',
        ambiente: 'homologacao',
        serie: 1,
        emitir_auto: true,
        ncm: '21069090',
        cfop: '5102',
        csosn: '102',
        url: '',
        url_padrao: '',
        token_definido: false,
        caminhos: { caminho_emitir: '', caminho_consultar: '', caminho_cancelar: '' },
      }),
      'GET /api/admin/fiscal/notas': () => [],
      'GET /api/admin/tef': () => ({ modo: 'desligado', parcelas_max: 12, token_definido: false }),
      'PUT /api/admin/tef': (c) => ({ ...(c.corpo as object), token_definido: false }),
      'POST /api/admin/tef/token': () => ({ modo: 'agente', parcelas_max: 6, token_definido: true, token: 'segredo123' }),
      'GET /api/admin/senhas': () => ({ ativo: false, tipos: ['balcao'], mostrar_nome: true, pronto_min: 15, falar: true, link: null }),
      'GET /api/admin/whatsapp': () => ({ provedor: 'desligado', url: '', instancia: '', apikey_definida: false, avisar_pronto: true, texto_retirada: '', texto_entrega: '' }),
      'GET /api/admin/whatsapp/mensagens': () => [],
      'GET /api/admin/ifood': () => ({ provedor: 'desligado', merchant_id: '', client_id: '', client_secret_definido: false, confirmar_auto: true, credenciais_da_plataforma: false }),
      'GET /api/admin/ifood/pedidos': () => [],
    })
    const w = mount(IntegracoesView)
    await flushPromises()
    const tef = w.find('section[aria-labelledby="t-tef"]')
    await tef.find('select').setValue('agente')
    await tef.find('input[type="number"]').setValue(6)
    await tef.find('form').trigger('submit')
    await flushPromises()
    expect(chamadas.find((c) => c.method === 'PUT')!.corpo).toEqual({ modo: 'agente', parcelas_max: 6 })
    await tef.findAll('button').find((b) => b.text() === 'Gerar token')!.trigger('click')
    await flushPromises()
    expect(tef.text()).toContain('segredo123')
    await tef.findAll('button').find((b) => b.text() === 'Já copiei')!.trigger('click')
    expect(tef.text()).not.toContain('segredo123')
  })
})
