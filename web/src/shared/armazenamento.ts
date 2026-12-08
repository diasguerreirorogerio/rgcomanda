/** localStorage/sessionStorage com try/catch (modo privado do Safari etc.). */

export function ler(chave: string, area: 'local' | 'sessao' = 'local'): string | null {
  try {
    return (area === 'local' ? localStorage : sessionStorage).getItem(chave)
  } catch {
    return null
  }
}

export function gravar(chave: string, valor: string, area: 'local' | 'sessao' = 'local'): void {
  try {
    ;(area === 'local' ? localStorage : sessionStorage).setItem(chave, valor)
  } catch {
    // Sem armazenamento disponível: segue só em memória.
  }
}
