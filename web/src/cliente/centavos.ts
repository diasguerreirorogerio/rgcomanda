/**
 * Aritmética de dinheiro em inteiros (centavos e milésimos), para mostrar ao
 * cliente uma prévia do carrinho sem erro de float. O valor que vale é o que
 * o servidor devolve ao criar o pedido.
 */

/** "12.50" → 1250. */
export function paraCentavos(decimal: string): number {
  const m = /^(-)?(\d+)(?:\.(\d{1,2}))?$/.exec(decimal.trim())
  if (!m) return 0
  const v = Number(m[2]) * 100 + Number((m[3] ?? '').padEnd(2, '0'))
  return m[1] ? -v : v
}

/** "0.455" → 455 (milésimos). */
export function paraMilesimos(quantidade: string): number {
  const m = /^(\d+)(?:\.(\d{1,3}))?$/.exec(quantidade.trim())
  if (!m) return 0
  return Number(m[1]) * 1000 + Number((m[2] ?? '').padEnd(3, '0'))
}

/** 1250 → "12.50". */
export function deCentavos(c: number): string {
  const neg = c < 0
  const a = Math.abs(c)
  return `${neg ? '-' : ''}${Math.floor(a / 100)}.${String(a % 100).padStart(2, '0')}`
}

/** preço × quantidade com arredondamento half-up nos centavos (igual ao servidor). */
export function multiplicar(centavos: number, milesimos: number): number {
  return Math.floor((centavos * milesimos + 500) / 1000)
}

/** Texto de quantidade para exibir: "2", "0,455 kg". */
export function formatarQuantidade(q: string, unidade: 'un' | 'kg'): string {
  if (unidade === 'kg') return `${q.replace(/\.?0+$/, '').replace('.', ',')} kg`
  return String(Math.round(paraMilesimos(q) / 1000))
}
