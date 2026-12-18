/** Regras puras da tela de compras (testadas em compras.test.ts). */

export interface ItemCompra {
  insumo_id: string
  quantidade: string
  custo: string
}

/** Lê número digitado em pt-BR ("1.234,5" ou "1234.5"). Vazio ou inválido vira null. */
export function lerNumero(texto: string): number | null {
  const t = texto.trim()
  if (!t) return null
  const normal = t.includes(',') ? t.replace(/\./g, '').replace(',', '.') : t
  const n = Number(normal)
  return Number.isFinite(n) ? n : null
}

/** Soma do custo dos itens; ignora linhas incompletas. */
export function totalCompra(itens: ItemCompra[]): number {
  return itens.reduce((s, i) => s + (lerNumero(i.custo) ?? 0), 0)
}

/** Itens prontos para a API: só com insumo e quantidade > 0, sem insumo repetido. */
export function itensValidos(itens: ItemCompra[]): { itens: { insumo_id: string; quantidade: string; custo: string }[]; erro: string | null } {
  const vistos = new Set<string>()
  const saida: { insumo_id: string; quantidade: string; custo: string }[] = []
  for (const i of itens) {
    if (!i.insumo_id) continue
    const q = lerNumero(i.quantidade)
    if (q === null || q <= 0) return { itens: [], erro: 'Informe a quantidade de cada insumo.' }
    const c = lerNumero(i.custo) ?? 0
    if (c < 0) return { itens: [], erro: 'O custo não pode ser negativo.' }
    if (vistos.has(i.insumo_id)) return { itens: [], erro: 'Há um insumo repetido na compra.' }
    vistos.add(i.insumo_id)
    saida.push({ insumo_id: i.insumo_id, quantidade: String(q), custo: c.toFixed(2) })
  }
  if (!saida.length) return { itens: [], erro: 'Inclua ao menos um insumo.' }
  return { itens: saida, erro: null }
}

/** Data de hoje (YYYY-MM-DD) no fuso informado. */
export function hojeNoFuso(fuso = 'America/Sao_Paulo', agora = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: fuso }).format(agora)
}
