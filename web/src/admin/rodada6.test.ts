/** Horários especiais, resultado, comparação, limite por dia e observações rápidas. */
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ProdutoFolha from '@/cliente/ProdutoFolha.vue'
import type { Produto } from '@/cliente/tipos'
import { quandoAbre } from '@/shared/formato'
import ConfigView from './ConfigView.vue'
import ProdutoEditor from './ProdutoEditor.vue'
import ResultadoCard from './gestao/ResultadoCard.vue'
import { variacao } from './gestao/util'
import { gravarEspeciais, gravarExtras, lerEspeciais } from './horarios'

const json = (corpo: unknown) =>
  new Response(JSON.stringify(corpo), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
const texto = (t: string) => t.replace(/\u00a0/g, ' ')

afterEach(() => vi.unstubAllGlobals())

describe('horários', () => {
  it('converte entre a tela e a API', () => {
    expect(gravarExtras([{ inicio: '18:00', fim: '02:00', dias: [6, 5] }])[0].dias).toEqual([5, 6])
    expect(
      gravarExtras([{ inicio: '18:00', fim: '02:00', dias: [0, 1, 2, 3, 4, 5, 6] }])[0].dias,
    ).toBeNull()
    const lidos = lerEspeciais(
      [
        { data: '2026-01-01', fechado: true },
        { data: '2026-12-25', fechado: true, motivo: 'Natal' },
      ],
      '2026-12-22',
    )
    expect(lidos.map((d) => d.data)).toEqual(['2026-12-25'])
    expect(gravarEspeciais(lidos)).toEqual([
      { data: '2026-12-25', fechado: true, motivo: 'Natal' },
    ])
  })

  it('diz quando a loja abre', () => {
    const agora = new Date('2026-12-24T23:30:00-03:00')
    const fuso = 'America/Sao_Paulo'
    expect(quandoAbre('2026-12-24T23:45:00-03:00', fuso, agora)).toBe('hoje às 23:45')
    expect(quandoAbre('2026-12-25T07:00:00-03:00', fuso, agora)).toBe('amanhã às 07:00')
    expect(quandoAbre('2026-12-26T07:00:00-03:00', fuso, agora)).toContain('26/12, às 07:00')
  })

  it('configura feriado e horário de fim de semana', async () => {
    const config = {
      taxa_servico_pct: '0',
      horario_funcionamento: { inicio: '07:00', fim: '18:00', dias: [0, 1, 2, 3, 4] },
      horarios_extras: [],
      dias_especiais: [],
      mensagem_boas_vindas: '',
    }
    let enviado: Record<string, unknown> = {}
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        if (init.method === 'PUT') enviado = JSON.parse(init.body as string)
        return url === '/api/admin/config'
          ? json({ ...config, ...enviado })
          : json({ modo: 'desligado', psp: 'fake', credenciais: {}, psps: [] })
      }),
    )
    const pinia = createPinia()
    setActivePinia(pinia)
    const w = mount(ConfigView, { global: { plugins: [pinia] } })
    await flushPromises()
    await w.get('[data-teste=novo-extra]').trigger('click')
    await w.get('[data-teste=novo-especial]').trigger('click')
    const especial = w.get('[data-teste=especial]')
    await especial.get('input[type=date]').setValue('2099-12-25')
    await especial.get('input[maxlength]').setValue('Natal')
    await w.findAll('form')[0].trigger('submit')
    await flushPromises()
    expect(enviado.horarios_extras).toEqual([{ inicio: '08:00', fim: '14:00', dias: [5, 6] }])
    expect(enviado.dias_especiais).toEqual([{ data: '2099-12-25', fechado: true, motivo: 'Natal' }])
  })
})

describe('resultado e comparação', () => {
  it('calcula a variação', () => {
    expect(variacao('112', '100')).toBe('▲ 12%')
    expect(variacao('95.00', '100.00')).toBe('▼ 5%')
    expect(variacao(3, 3)).toBe('= igual')
    expect(variacao(3, 0)).toBeNull()
  })

  it('mostra o resultado do período', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        json({
          linhas: [
            { codigo: 'receita', nome: 'Contas fechadas', valor: '100.00' },
            { codigo: 'cmv', nome: 'CMV', valor: '-30.00' },
          ],
          resultado: '70.00',
          resultado_pct: '70.0',
          produtos_sem_custo: 2,
          despesas: [
            { descricao: 'Aluguel', vencimento: '2026-12-05', valor: '10.00', status: 'paga' },
          ],
        }),
      ),
    )
    const w = mount(ResultadoCard)
    await flushPromises()
    expect(texto(w.get('[data-teste=resultado]').text())).toContain('R$ 70,00')
    expect(w.text()).toContain('70,0% da receita')
    expect(texto(w.text())).toContain('05/12 · Aluguel: R$ 10,00 (paga)')
    expect(w.text()).toContain('2 produto(s) vendido(s) sem custo')
  })
})

describe('produto', () => {
  const produto: Produto = {
    id: 'p1',
    nome: 'Burger',
    descricao: null,
    preco: '20.00',
    unidade: 'un',
    foto_url: null,
    foto_thumb_url: null,
    disponivel: true,
    destaque: false,
    grupos: [],
    sugestoes: [],
    restam: '4',
    observacoes_rapidas: ['sem cebola', 'bem passado'],
  }

  it('junta os botões de observação ao texto e mostra quanto resta', async () => {
    const w = mount(ProdutoFolha, { props: { produto, sugestoes: [], podePedir: true } })
    expect(w.text()).toContain('restam 4 hoje')
    const [cebola, passado] = w.findAll('.rapidas button')
    await cebola.trigger('click')
    await passado.trigger('click')
    await cebola.trigger('click')
    expect(passado.attributes('aria-pressed')).toBe('true')
    await w.get('textarea').setValue('sem sal ')
    await w.get('.adicionar').trigger('click')
    expect(w.emitted('adicionar')![0][2]).toBe('bem passado, sem sal')
  })

  it('não deixa passar de 200 letras', async () => {
    const w = mount(ProdutoFolha, { props: { produto, sugestoes: [], podePedir: true } })
    await w.get('textarea').setValue('x'.repeat(195))
    expect(w.get('.rapidas button').attributes('disabled')).toBeDefined()
  })

  it('grava limite e observações no cadastro', async () => {
    let enviado: Record<string, unknown> = {}
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        if (init.method === 'POST') enviado = JSON.parse(init.body as string)
        return url.endsWith('/adicionais')
          ? json([])
          : json({ ...enviado, id: 'n1', grupo_ids: [], sugestao_ids: [] })
      }),
    )
    const w = mount(ProdutoEditor, {
      props: { produtoId: null, categoriaId: 'c1', categorias: [], produtos: [] },
    })
    await flushPromises()
    await w.get('input[maxlength="120"]').setValue('Feijoada')
    await w.get('input[inputmode=decimal]').setValue('35,00')
    await w.get('input[name=limite]').setValue('30')
    await w.get('input[name=observacoes]').setValue('sem couve, , pouca farofa')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(enviado.limite_dia).toBe(30)
    expect(enviado.observacoes_rapidas).toEqual(['sem couve', 'pouca farofa'])
    expect(enviado).not.toHaveProperty('observacoes')
  })
})
