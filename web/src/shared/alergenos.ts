/** Alérgenos e restrições do cardápio: espelha `ALERGENOS` em `api/app/schemas/cardapio.py`. */
import type { Categoria, Produto } from '@/cliente/tipos'

export const ALERGENOS: Record<string, string> = {
  gluten: 'Contém glúten',
  lactose: 'Contém lactose',
  leite: 'Contém leite',
  ovo: 'Contém ovo',
  soja: 'Contém soja',
  amendoim: 'Contém amendoim',
  castanhas: 'Contém castanhas',
  peixe: 'Contém peixe',
  crustaceos: 'Contém crustáceos',
  gergelim: 'Contém gergelim',
  vegano: 'Vegano',
  vegetariano: 'Vegetariano',
  sem_acucar: 'Sem açúcar',
  picante: 'Picante',
}

/** Filtros que o cliente liga no cardápio. */
export const FILTROS = {
  sem_gluten: 'Sem glúten',
  sem_lactose: 'Sem lactose',
  vegetariano: 'Vegetariano',
  vegano: 'Vegano',
} as const
export type Filtro = keyof typeof FILTROS

function passa(p: Produto, f: Filtro): boolean {
  const a = p.alergenos ?? []
  if (f === 'sem_gluten') return !a.includes('gluten')
  if (f === 'sem_lactose') return !a.includes('lactose') && !a.includes('leite')
  if (f === 'vegano') return a.includes('vegano')
  return a.includes('vegano') || a.includes('vegetariano')
}

/** Categorias só com os produtos que passam em todos os filtros ligados. */
export function aplicarFiltros(categorias: Categoria[], filtros: Filtro[]): Categoria[] {
  if (!filtros.length) return categorias
  return categorias
    .map((c) => ({ ...c, produtos: c.produtos.filter((p) => filtros.every((f) => passa(p, f))) }))
    .filter((c) => c.produtos.length)
}

/** O cardápio mostra os filtros só se a loja marcou alérgenos em algum produto. */
export function temAlergenos(categorias: Categoria[]): boolean {
  return categorias.some((c) => c.produtos.some((p) => (p.alergenos ?? []).length))
}

export function rotulos(codigos: string[] | undefined): string[] {
  return (codigos ?? []).map((c) => ALERGENOS[c]).filter((r): r is string => !!r)
}
