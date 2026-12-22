import { describe, expect, it } from 'vitest'
import { itensParaRepetir } from './repetir'
import type { ItemPedido, Pedido, Produto } from './tipos'

const produto = (id: string, extra: Partial<Produto> = {}) =>
  ({ id, nome: id, preco: '10.00', unidade: 'un', disponivel: true, grupos: [], ...extra }) as Produto
const pao = {
  id: 'g',
  nome: 'Pão',
  min_escolhas: 1,
  max_escolhas: 1,
  obrigatorio: true,
  opcoes: [{ id: 'o1', nome: 'Francês', preco_extra: '0.50' }],
}
const item = (produto_id: string | null, extra: Partial<ItemPedido> = {}) =>
  ({
    produto_id,
    nome: `Item ${produto_id}`,
    quantidade: '2.000',
    unidade: 'un',
    adicionais: [],
    observacao: null,
    status: 'normal',
    ...extra,
  }) as ItemPedido
const opcao = (opcao_id?: string) => ({ grupo: 'Pão', nome: 'x', preco_extra: '0.00', opcao_id })

const repetir = (itens: ItemPedido[], produtos: Produto[]) =>
  itensParaRepetir({ itens } as Pedido, new Map(produtos.map((p) => [p.id, p])), (p) => p.disponivel)

describe('pedir de novo', () => {
  it('usa o produto e os adicionais de agora', () => {
    const r = repetir(
      [item('a', { adicionais: [opcao('o1')], observacao: 'sem sal' })],
      [produto('a', { grupos: [pao] })],
    )
    expect(r.fora).toEqual([])
    expect(r.itens[0]).toMatchObject({
      quantidade: '2',
      observacao: 'sem sal',
      opcoes: [{ id: 'o1', preco_extra: '0.50' }],
    })
  })

  it('deixa de fora o que não dá mais, sem repetir cancelado', () => {
    const r = repetir(
      [
        item('esgotado'),
        item('sumiu'),
        item(null),
        item('grupo', { adicionais: [opcao('velha')] }), // opção retirada do cardápio
        item('semId', { adicionais: [opcao()] }),
        item('novoObrigatorio'), // o grupo obrigatório foi criado depois do pedido
        item('ok', { status: 'cancelado' }),
        item('ok'),
      ],
      [
        produto('esgotado', { disponivel: false }),
        produto('grupo', { grupos: [pao] }),
        produto('semId', { grupos: [pao] }),
        produto('novoObrigatorio', { grupos: [pao] }),
        produto('ok'),
      ],
    )
    expect(r.itens.map((i) => i.produto.id)).toEqual(['ok'])
    expect(r.fora).toHaveLength(6)
  })
})
