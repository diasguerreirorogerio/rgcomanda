/** Quanto cada pessoa pediu, pelo nome que deu ao enviar. */
import { deCentavos, paraCentavos } from './centavos'
import type { Pedido } from './tipos'

export interface ConsumoPessoa {
  nome: string
  total: string
  /** Itens não cancelados, para dividir a conta. */
  itens: string[]
}

export const SEM_NOME = 'Sem nome'

/** Uma linha por nome (sem diferenciar maiúsculas), na ordem do primeiro pedido.
 * Vazio quando não há pelo menos dois grupos: não haveria o que separar. */
export function porPessoa(pedidos: Pedido[]): ConsumoPessoa[] {
  const grupos = new Map<string, { nome: string; centavos: number; itens: string[] }>()
  for (const p of pedidos) {
    if (p.status === 'cancelado') continue
    const itens = p.itens.filter((i) => i.status !== 'cancelado')
    if (!itens.length) continue
    const nome = p.nome_cliente?.trim() || SEM_NOME
    const chave = nome.toLocaleLowerCase('pt-BR')
    const g = grupos.get(chave) ?? { nome, centavos: 0, itens: [] }
    g.centavos += itens.reduce((s, i) => s + paraCentavos(i.total), 0)
    g.itens.push(...itens.map((i) => i.id))
    grupos.set(chave, g)
  }
  if (grupos.size < 2) return []
  return [...grupos.values()].map((g) => ({
    nome: g.nome,
    total: deCentavos(g.centavos),
    itens: g.itens,
  }))
}
