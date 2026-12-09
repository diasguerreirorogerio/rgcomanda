import type { Categoria } from './tipos'

/** Minúsculas e sem acento, para a busca do cardápio. */
export function normalizar(t: string): string {
  return t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
}

/** Categorias com só os produtos que casam com o termo (nome ou descrição). */
export function filtrarCardapio(categorias: Categoria[], busca: string): Categoria[] {
  const termo = normalizar(busca.trim())
  if (!termo) return categorias
  return categorias
    .map((c) => ({
      ...c,
      produtos: c.produtos.filter((p) => normalizar(`${p.nome} ${p.descricao ?? ''}`).includes(termo)),
    }))
    .filter((c) => c.produtos.length)
}
