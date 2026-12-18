export interface ProdutoSimples {
  id: string
  categoria_id: string
  nome: string
  preco: string
}
export interface CategoriaSimples {
  id: string
  nome: string
}

/** "2026-12-24T18:00" (campo datetime-local, hora da loja) → ISO com fuso. */
export function localParaIso(v: string): string | null {
  if (!v) return null
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? null : d.toISOString()
}

/** ISO → valor do campo datetime-local na hora deste aparelho. */
export function isoParaLocal(v: string | null): string {
  if (!v) return ''
  const d = new Date(v)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}

export const DIAS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']
