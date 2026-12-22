/** "Pedir de novo": monta os itens de um pedido antigo com o cardápio de agora. */
import { problemaNoGrupo } from './escolhas'
import type { ItemPedido, Pedido, Produto } from './tipos'

export interface ItemRepetido {
  produto: Produto
  quantidade: string
  opcoes: { id: string; nome: string; preco_extra: string }[]
  observacao: string
}

/** Opções do item que ainda existem; null se alguma sumiu ou a escolha não vale mais. */
function opcoesDe(item: ItemPedido, produto: Produto): ItemRepetido['opcoes'] | null {
  const escolhidas = new Set<string>()
  for (const a of item.adicionais) {
    if (!a.opcao_id) return null
    escolhidas.add(a.opcao_id)
  }
  const opcoes = produto.grupos.flatMap((g) => g.opcoes).filter((o) => escolhidas.has(o.id))
  if (opcoes.length !== escolhidas.size) return null
  for (const g of produto.grupos)
    if (problemaNoGrupo(g, g.opcoes.filter((o) => escolhidas.has(o.id)).length)) return null
  return opcoes
}

export function itensParaRepetir(
  pedido: Pedido,
  porId: Map<string, Produto>,
  podePedir: (p: Produto) => boolean,
): { itens: ItemRepetido[]; fora: string[] } {
  const itens: ItemRepetido[] = []
  const fora: string[] = []
  for (const i of pedido.itens) {
    if (i.status === 'cancelado') continue
    const produto = i.produto_id ? porId.get(i.produto_id) : undefined
    const opcoes = produto && podePedir(produto) ? opcoesDe(i, produto) : null
    if (!produto || !opcoes) {
      fora.push(i.nome)
      continue
    }
    itens.push({
      produto,
      quantidade: i.unidade === 'un' ? String(Math.trunc(Number(i.quantidade))) : i.quantidade,
      opcoes,
      observacao: i.observacao ?? '',
    })
  }
  return { itens, fora }
}
