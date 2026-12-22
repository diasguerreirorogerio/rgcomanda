import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import HistoricoView from './HistoricoView.vue'
import HojeCard from './HojeCard.vue'
import ImportarFolha from './ImportarFolha.vue'
import ReajusteFolha from './ReajusteFolha.vue'

const json = (c: unknown, status = 200) => new Response(JSON.stringify(c), { status })
const texto = (w: { text: () => string }) => w.text().replace(/\u00a0/g, ' ')

afterEach(() => vi.unstubAllGlobals())

describe('reajuste de preços', () => {
  it('mostra a prévia, aplica e descarta a prévia se algo mudar', async () => {
    const corpos: Record<string, unknown>[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_: string, init: RequestInit) => {
        corpos.push(JSON.parse(init.body as string))
        return json({
          mudancas: [{ produto_id: 'p', nome: 'Burger', de: '20.00', para: '18.40' }],
        })
      }),
    )
    const w = mount(ReajusteFolha, { props: { categorias: [], categoriaId: null } })
    await w.get('input[name=valor]').setValue('8,00')
    await w.findAll('select')[1].setValue('baixar')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(corpos[0]).toMatchObject({ tipo: 'pct', aplicar: false, categoria_ids: [] })
    expect(Number(corpos[0].valor)).toBe(-8)
    expect(texto(w)).toContain('R$ 20,00 → R$ 18,40')

    await w.get('input[name=valor]').setValue('9')
    expect(w.find('.aplicar').exists()).toBe(false) // a prévia era de outro valor
    await w.get('form').trigger('submit')
    await flushPromises()
    await w.get('.aplicar').trigger('click')
    await flushPromises()
    expect(corpos.at(-1)).toMatchObject({ aplicar: true })
    expect(w.emitted('aplicado')).toEqual([[1]])
  })

  it('não envia sem valor', async () => {
    const f = vi.fn()
    vi.stubGlobal('fetch', f)
    const w = mount(ReajusteFolha, { props: { categorias: [], categoriaId: null } })
    await w.get('input[name=valor]').setValue('abc')
    await w.get('form').trigger('submit')
    expect(f).not.toHaveBeenCalled()
    expect(w.get('[role=alert]').text()).toContain('Informe quanto')
  })
})

describe('planilha do cardápio', () => {
  const resultado = {
    aplicado: false,
    criar: 1,
    atualizar: 0,
    iguais: 2,
    categorias_novas: ['Doces'],
    erros: [] as { linha: number; mensagem: string }[],
    total_erros: 0,
    mudancas: [{ linha: 2, acao: 'criar', nome: 'Pudim', campos: [] }],
  }

  async function enviar(respostas: unknown[]) {
    const urls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        urls.push(url)
        return json(respostas.shift())
      }),
    )
    const w = mount(ImportarFolha)
    const campo = w.get('input[type=file]')
    Object.defineProperty(campo.element, 'files', { value: [new File(['x'], 'c.csv')] })
    await campo.trigger('change')
    await flushPromises()
    return { w, urls }
  }

  it('confere antes e só grava quando confirmado', async () => {
    const { w, urls } = await enviar([resultado, { ...resultado, aplicado: true }])
    expect(urls).toEqual(['/api/admin/cardapio/importar?aplicar=false'])
    expect(w.text()).toContain('Categorias novas: Doces')
    await w.get('.aplicar').trigger('click')
    await flushPromises()
    expect(urls[1]).toContain('aplicar=true')
    expect(w.emitted('aplicado')).toEqual([[1]])
  })

  it('com erro, aponta a linha e não deixa gravar', async () => {
    const { w } = await enviar([
      { ...resultado, erros: [{ linha: 3, mensagem: 'falta o preço' }], total_erros: 1 },
    ])
    expect(w.text()).toContain('Linha 3: falta o preço')
    expect(w.find('.aplicar').exists()).toBe(false)
  })
})

describe('início do admin', () => {
  it('mostra vendas, comparação, meta e o que precisa de atenção', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        json({
          vendas: '330.00',
          pedidos: 10,
          ticket_pedido: '33.00',
          recebido: '200.00',
          semana_passada: { vendas: '400.00', pedidos: 12, variacao_pct: -18 },
          meta: '1000.00',
          meta_pct: 33,
          contas_abertas: 1,
          valor_em_aberto: '130.00',
          na_cozinha: 3,
          atrasados: 2,
          chamados: 0,
          esgotados: 1,
          estoque_baixo: 0,
          pausada_ate: null,
        }),
      ),
    )
    const w = mount(HojeCard, { global: { stubs: { RouterLink: RouterLinkStub } } })
    await flushPromises()
    const t = texto(w)
    expect(t).toContain('R$ 330,00')
    expect(t).toContain('▼ 18% abaixo')
    expect(t).toContain('33% de R$ 1.000,00')
    expect(t).toContain('3 na cozinha, 2 com atraso')
    expect(t).toContain('1 produto esgotado')
    expect(t).not.toContain('chamado')
    w.unmount()
  })
})

describe('histórico', () => {
  it('lista, filtra e troca de página com o mesmo filtro', async () => {
    const urls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        urls.push(url)
        if (url.endsWith('/usuarios')) return json([{ id: 'u1', nome: 'Ana' }])
        return json({
          total: 60,
          por_pagina: 50,
          itens: [
            {
              id: 'e1',
              criado_em: '2026-05-10T12:00:00Z',
              acao: 'Item cancelado',
              onde: 'Mesa 01 · pedido 007',
              detalhes: 'Burger · motivo Queimou',
              usuario: 'Ana',
              importante: true,
            },
          ],
        })
      }),
    )
    const w = mount(HistoricoView)
    await flushPromises()
    expect(w.get('tbody').text()).toContain('Mesa 01 · pedido 007')
    await w.findAll('select')[0].setValue('caixa') // ainda não clicou em Ver
    await w.findAll('.paginas button')[1].trigger('click')
    await flushPromises()
    expect(urls.at(-1)).toContain('grupo=importantes&pagina=2')
    await w.findAll('select')[1].setValue('u1')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(urls.at(-1)).toContain('grupo=caixa&usuario_id=u1&pagina=1')
  })
})
