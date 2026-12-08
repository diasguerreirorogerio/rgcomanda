import { describe, expect, it } from 'vitest'
import { formatarDataHora, formatarHora, formatarReais } from './formato'

// Intl usa espaço não separável entre "R$" e o número.
const normalizar = (s: string) => s.replace(/\s/g, ' ')

describe('formatarReais', () => {
  it('usa R$ e vírgula decimal', () => {
    expect(normalizar(formatarReais('12.5'))).toBe('R$ 12,50')
    expect(normalizar(formatarReais(1234.56))).toBe('R$ 1.234,56')
  })

  it('trata valor inválido como zero', () => {
    expect(normalizar(formatarReais('abc'))).toBe('R$ 0,00')
  })
})

describe('datas', () => {
  it('exibe no fuso America/Sao_Paulo', () => {
    // 15:30 UTC = 12:30 em São Paulo (UTC-3)
    expect(formatarHora('2026-03-10T15:30:00Z')).toBe('12:30')
    expect(formatarDataHora('2026-03-10T02:00:00Z')).toBe('09/03/2026, 23:00')
  })
})
