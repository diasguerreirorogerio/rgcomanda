import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AvaliacaoCartao from '@/cliente/AvaliacaoCartao.vue'
import ContaSessao from '@/cliente/ContaSessao.vue'
import FidelidadeCartao from '@/cliente/FidelidadeCartao.vue'
import type { Sessao } from '@/cliente/tipos'
import XmlNotaCard from './XmlNotaCard.vue'
import ConferenciaCard from './gestao/ConferenciaCard.vue'
import MargemCard from './gestao/MargemCard.vue'
import { diasAtras, faixaMargem, pct, situacaoRepasse } from './gestao/util'

const json = (c: unknown, status = 200) => new Response(JSON.stringify(c), { status })

const sessao = (extra: Partial<Sessao> = {}): Sessao => ({
  id: 's1',
  status: 'aberta',
  nome_cliente: null,
  subtotal: '18.00',
  taxa_servico: '0.00',
  desconto: '0.00',
  total: '0.00',
  total_pago: '0.00',
  pedidos: [],
  chamados: [],
  ...extra,
})

afterEach(() => vi.unstubAllGlobals())

describe('ajudantes de gestão', () => {
  it('formata porcentagem, faixa de margem e situação do repasse', () => {
    expect(pct('62.5')).toBe('62,5%')
    expect(pct(null)).toBe('—')
    expect(faixaMargem('70')).toBe('boa')
    expect(faixaMargem('40')).toBe('media')
    expect(faixaMargem('10')).toBe('baixa')
    expect(faixaMargem(null)).toBe('sem')
    expect(situacaoRepasse('0.02', true)).toBe('confere')
    expect(situacaoRepasse('-2.00', false)).toBe('falta')
    expect(situacaoRepasse('3.00', false)).toBe('sobra')
    expect(diasAtras(1, new Date(2026, 0, 1))).toBe('2025-12-31')
  })
})

describe('conta do cliente com rodízio, couvert e consumação', () => {
  it('mostra as linhas novas e o item do rodízio sem preço', () => {
    const s = sessao({
      rodizio: { id: 'r', nome: 'Pizza', adultos: 2, criancas: 1, valor: '149.70', categorias: [] },
      couvert: '15.00',
      consumacao_complemento: '5.00',
      total: '187.70',
      pedidos: [
        {
          id: 'p1',
          numero: 1,
          status: 'recebido',
          origem: 'qr',
          total: '0.00',
          criado_em: '2026-12-22T20:00:00Z',
          itens: [
            {
              id: 'i1',
              produto_id: 'x',
              nome: 'Calabresa',
              quantidade: '2',
              unidade: 'un',
              preco_unitario: '0.00',
              adicionais: [],
              total: '0.00',
              observacao: null,
              status: 'normal',
              rodizio: true,
            },
          ],
        },
      ] as unknown as Sessao['pedidos'],
    })
    const w = mount(ContaSessao, { props: { sessao: s, atualizando: false } })
    expect(w.text()).toContain('Rodízio Pizza')
    expect(w.text()).toContain('2 adultos')
    expect(w.text()).toContain('1 criança')
    expect(w.text()).toContain('Couvert artístico')
    expect(w.text()).toContain('Consumação mínima')
    expect(w.text()).toMatch(/Calabresa[\s\S]*Rodízio/)
  })
})

describe('avaliação no Google', () => {
  it('mostra o botão só com link do Google', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => json({ id: 'a', nota: 5, google_url: 'https://g.page/r/abc/review' }, 201)),
    )
    const w = mount(AvaliacaoCartao, { props: { token: 't', sessaoId: 's1', cabecalhos: {} } })
    await w.findAll('.estrelas button')[4].trigger('click')
    await w.get('form').trigger('submit')
    await flushPromises()
    const a = w.get('a')
    expect(a.attributes('href')).toBe('https://g.page/r/abc/review')
    expect(a.attributes('rel')).toContain('noopener')
  })

  it('ignora link que não é do Google', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ id: 'a', nota: 5, google_url: 'https://golpe.com/x' }, 201)))
    const w = mount(AvaliacaoCartao, { props: { token: 't', sessaoId: 's1', cabecalhos: {} } })
    await w.findAll('.estrelas button')[4].trigger('click')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(w.find('a').exists()).toBe(false)
    expect(w.text()).toContain('Obrigado')
  })
})

describe('indique um amigo', () => {
  it('manda o código do amigo e mostra o próprio código depois', async () => {
    const chamadas: RequestInit[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init: RequestInit) => {
        chamadas.push(init)
        return json(
          sessao({
            fidelidade: {
              telefone: '(62) •••••-0001',
              nome: null,
              saldo: '0.00',
              previsto: '1.00',
              pode_usar: false,
              codigo_indicacao: 'ABC234',
              indicacao_bonus: '10.00',
            },
          }),
        )
      }),
    )
    const config = { pct: '5.00', validade_dias: 90, resgate_minimo: '5.00', indicacao_bonus: '10.00' }
    const w = mount(FidelidadeCartao, {
      props: { token: 't', config, sessao: sessao(), cabecalhos: {} },
      global: { stubs: { RouterLink: true } },
    })
    const campos = w.findAll('input')
    await campos[0].setValue('62999990001')
    await w.get('input[autocapitalize="characters"]').setValue('xyz789')
    await w.get('input[type="checkbox"]').setValue(true)
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(JSON.parse(chamadas[0].body as string).codigo_indicacao).toBe('xyz789')
    const atualizada = w.emitted('atualizada')![0][0] as Sessao
    const w2 = mount(FidelidadeCartao, {
      props: { token: 't', config, sessao: atualizada, cabecalhos: {} },
      global: { stubs: { RouterLink: true } },
    })
    expect(w2.text()).toContain('ABC234')
    expect(w2.text()).toContain('R$')
  })
})

describe('telas de gestão', () => {
  it('margem: marca produto sem ficha e mostra totais', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        json({
          itens: [
            {
              produto_id: '1',
              produto: 'Burger',
              categoria: 'Lanches',
              preco: '20.00',
              custo: '7.50',
              custo_completo: true,
              margem: '12.50',
              margem_pct: '62.5',
              cmv_pct: '37.5',
              vendidos: '3',
              receita: '60.00',
              cmv: '22.50',
              lucro_bruto: '37.50',
            },
            {
              produto_id: '2',
              produto: 'Refri',
              categoria: 'Bebidas',
              preco: '6.00',
              custo: null,
              custo_completo: false,
              margem: null,
              margem_pct: null,
              cmv_pct: null,
              vendidos: '0',
              receita: '0.00',
              cmv: '0.00',
              lucro_bruto: '0.00',
            },
          ],
          totais: {
            receita: '60.00',
            receita_rodizio: '0.00',
            cmv: '22.50',
            cmv_pct: '37.5',
            lucro_bruto: '37.50',
            produtos_sem_custo: 1,
          },
        }),
      ),
    )
    const w = mount(MargemCard)
    await flushPromises()
    expect(w.text()).toContain('62,5%')
    expect(w.text()).toContain('sem ficha')
    expect(w.text()).toContain('1 produto(s) sem ficha')
  })

  it('conferência: diz quanto falta no dia com diferença', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url.includes('/taxas')
          ? json({ credito: { taxa_pct: '3.00', prazo_dias: 30, nome: 'Crédito' } })
          : json({
              linhas: [
                {
                  data: '2027-01-21',
                  origem: 'credito',
                  origem_nome: 'Crédito',
                  vendas: 1,
                  bruto: '100.00',
                  taxa: '3.00',
                  liquido_previsto: '97.00',
                  recebido: '95.00',
                  diferenca: '-2.00',
                  confere: false,
                },
              ],
              totais: [],
              divergencias: 1,
              repasses: [],
            }),
      ),
    )
    const w = mount(ConferenciaCard)
    await flushPromises()
    expect(w.text()).toContain('1 dia(s) com diferença')
    expect(w.text()).toMatch(/Faltam\s+R\$\s*2,00/)
  })

  it('XML: lê a prévia e manda cada item com o insumo e o fator', async () => {
    const corpos: unknown[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit) => {
        corpos.push(JSON.parse(init.body as string))
        if (url.endsWith('/previa'))
          return json({
            chave: '5'.repeat(44),
            numero: '1234',
            emitida_em: null,
            emitente: { documento: '1', nome: 'Dist', fantasia: null },
            fornecedor: null,
            total: '84.00',
            itens: [
              {
                numero: 1,
                codigo: 'PAO',
                descricao: 'PAO CX 50',
                unidade: 'CX',
                quantidade: '2',
                custo: '84.00',
                insumo_id: 'ins-pao',
                fator: '50',
                sugestao: 'anterior',
              },
            ],
            duplicatas: [],
            ja_importada: false,
            outro_destinatario: false,
          })
        return json({ nota: {}, contas: [] }, 201)
      }),
    )
    const w = mount(XmlNotaCard, {
      props: { insumos: [{ id: 'ins-pao', nome: 'Pão', unidade: 'un', ativo: true }] },
    })
    const arquivo = new File(['<nfe/>'], 'nota.xml', { type: 'text/xml' })
    const input = w.get('input[type="file"]')
    Object.defineProperty(input.element, 'files', { value: [arquivo] })
    await input.trigger('change')
    await flushPromises()
    await new Promise((r) => setTimeout(r, 10))
    await flushPromises()
    expect(w.text()).toContain('fornecedor novo')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(corpos[1]).toMatchObject({ itens: [{ numero: 1, insumo_id: 'ins-pao', fator: '50' }] })
    expect(w.emitted('importada')).toBeTruthy()
  })
})

describe('ponto do funcionário', () => {
  it('marca o próximo tipo que a tela mostra', async () => {
    const { default: PontoView } = await import('@/shared/PontoView.vue')
    const corpos: unknown[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init?: RequestInit) => {
        if (init?.method === 'POST') {
          corpos.push(JSON.parse(init.body as string))
          return json(
            {
              registro: { id: 'r1', tipo: 'entrada', hora_local: '22/12 08:01', origem: 'app', cancelado: false },
              proximo: 'saida',
              trabalhando: true,
              hoje: [{ id: 'r1', tipo: 'entrada', hora_local: '22/12 08:01', origem: 'app', cancelado: false }],
            },
            201,
          )
        }
        return json({ proximo: 'entrada', trabalhando: false, hoje: [] })
      }),
    )
    const w = mount(PontoView, { global: { stubs: { AreaInterna: { template: '<div><slot /></div>' } } } })
    await flushPromises()
    expect(w.text()).toContain('Marcar entrada')
    await w.get('button.primario').trigger('click')
    await flushPromises()
    expect(corpos[0]).toEqual({ tipo: 'entrada' })
    expect(w.text()).toContain('Entrada marcada às 08:01')
    expect(w.text()).toContain('Marcar saída')
  })
})
