/**
 * Conversão entre o que a pessoa digita ("12,50", "1.234,5") e o formato da
 * API (string decimal "12.50"). O front nunca calcula total com float: só
 * converte texto para exibir e enviar.
 */

/** "12,5" → "12.50"; "1.234,56" → "1234.56"; inválido → null. */
export function paraDecimal(texto: string): string | null {
  let t = texto.trim().replace(/^R\$\s*/i, '').replace(/\s/g, '')
  if (!t) return null
  if (t.includes(',')) {
    // Formato brasileiro: ponto é milhar, vírgula é decimal.
    t = t.replace(/\./g, '').replace(',', '.')
  } else if (/^\d{1,3}(\.\d{3})+$/.test(t)) {
    // "1.234" sem vírgula: ponto de milhar.
    t = t.replace(/\./g, '')
  }
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null
  const [inteiro, frac = ''] = t.split('.')
  return `${BigInt(inteiro)}.${frac.padEnd(2, '0')}`
}

/** "12.50" → "12,50" (para preencher campos de edição). */
export function paraTexto(decimal: string | null | undefined): string {
  if (!decimal) return ''
  const [inteiro, frac = '00'] = decimal.split('.')
  return `${inteiro},${frac.padEnd(2, '0').slice(0, 2)}`
}
