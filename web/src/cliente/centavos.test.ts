import { describe, expect, it } from 'vitest'
import {
  deCentavos,
  formatarQuantidade,
  multiplicar,
  paraCentavos,
  paraMilesimos,
} from './centavos'

describe('centavos', () => {
  it('converte sem float', () => {
    expect(paraCentavos('12.50')).toBe(1250)
    expect(paraCentavos('0.1')).toBe(10)
    expect(paraCentavos('7')).toBe(700)
    expect(paraCentavos('lixo')).toBe(0)
    expect(deCentavos(1250)).toBe('12.50')
    expect(deCentavos(5)).toBe('0.05')
    expect(paraMilesimos('0.455')).toBe(455)
    expect(paraMilesimos('2')).toBe(2000)
  })

  it('multiplica com half-up igual ao servidor', () => {
    // 69,90 × 0,455 = 31,8045 → 31,80
    expect(deCentavos(multiplicar(6990, 455))).toBe('31.80')
    // 0,10 × 0,005 = 0,0005 → 0,00 ; 0,10 × 0,050 = 0,005 → 0,01
    expect(multiplicar(10, 5)).toBe(0)
    expect(multiplicar(10, 50)).toBe(1)
    // 0,1 + 0,2 em float daria 0,30000000000000004
    expect(deCentavos(paraCentavos('0.10') + paraCentavos('0.20'))).toBe('0.30')
  })

  it('formata quantidade', () => {
    expect(formatarQuantidade('3', 'un')).toBe('3')
    expect(formatarQuantidade('0.500', 'kg')).toBe('0,5 kg')
    expect(formatarQuantidade('1.250', 'kg')).toBe('1,25 kg')
  })
})
