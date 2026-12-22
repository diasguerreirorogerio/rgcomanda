/** Ajudantes das telas de gestão (margem, previsão, conferência e ponto). */
import { apiArquivo, ErroApi } from '@/shared/api'

export function isoLocal(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export function diasAtras(n: number, base = new Date()): string {
  return isoLocal(new Date(base.getFullYear(), base.getMonth(), base.getDate() - n))
}

export function mensagem(e: unknown, padrao = 'Algo deu errado. Tente novamente.'): string {
  if (e instanceof ErroApi) {
    const campos = (e.detalhes?.campos ?? []) as { campo: string; mensagem: string }[]
    if (campos.length) return campos.map((c) => `${c.campo}: ${c.mensagem}`).join('; ')
    const linhas = e.detalhes?.linhas as number[] | undefined
    if (linhas?.length) return `${e.message} Linhas: ${linhas.join(', ')}.`
    return e.message
  }
  return padrao
}

export async function baixarCsv(caminho: string, arquivo: string): Promise<void> {
  const blob = await apiArquivo(caminho)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = arquivo
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** "62.5" → "62,5%"; vazio vira "—". */
export function pct(v: string | null | undefined): string {
  return v == null ? '—' : `${v.replace('.', ',')}%`
}

/** Mudança em relação ao período anterior: "▲ 12%", "▼ 5%", "= igual"; null sem base. */
export function variacao(atual: string | number, anterior: string | number): string | null {
  const antes = Number(anterior)
  if (!(antes > 0)) return null
  const v = Math.round(((Number(atual) - antes) / antes) * 100)
  return v === 0 ? '= igual' : `${v > 0 ? '▲' : '▼'} ${Math.abs(v)}%`
}

/** Faixa da margem para a cor da linha (o texto sempre mostra o número). */
export function faixaMargem(margemPct: string | null): 'boa' | 'media' | 'baixa' | 'sem' {
  if (margemPct == null) return 'sem'
  const v = Number(margemPct)
  if (v >= 60) return 'boa'
  if (v >= 35) return 'media'
  return 'baixa'
}

/** Diferença do repasse: "-2.00" → "falta", "0.00" → "confere", "3.00" → "sobra". */
export function situacaoRepasse(diferenca: string, confere: boolean): 'confere' | 'falta' | 'sobra' {
  if (confere) return 'confere'
  return Number(diferenca) < 0 ? 'falta' : 'sobra'
}

/** Lê o arquivo escolhido pelo usuário como texto (XML da nota, CSV do extrato). */
export function lerArquivo(arquivo: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const leitor = new FileReader()
    leitor.onload = () => resolve(String(leitor.result ?? ''))
    leitor.onerror = () => reject(leitor.error)
    leitor.readAsText(arquivo)
  })
}
