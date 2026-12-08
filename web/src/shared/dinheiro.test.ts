import { describe, expect, it } from 'vitest'
import { paraDecimal, paraTexto } from './dinheiro'

describe('paraDecimal', () => {
  it.each([
    ['12,50', '12.50'],
    ['12,5', '12.50'],
    ['12', '12.00'],
    ['12.5', '12.50'],
    ['R$ 7,00', '7.00'],
    ['1.234,56', '1234.56'],
    ['1.234', '1234.00'],
    [' 0,99 ', '0.99'],
    ['007', '7.00'],
  ])('%s → %s', (entrada, saida) => {
    expect(paraDecimal(entrada)).toBe(saida)
  })

  it.each(['', 'abc', '12,345', '-5', '1,2,3', '12.3.4'])('recusa %j', (entrada) => {
    expect(paraDecimal(entrada)).toBeNull()
  })
})

describe('paraTexto', () => {
  it('converte para o formato brasileiro', () => {
    expect(paraTexto('12.50')).toBe('12,50')
    expect(paraTexto('7')).toBe('7,00')
    expect(paraTexto(null)).toBe('')
  })
})
