import { describe, expect, it } from 'vitest'
import { hojeNoFuso, itensValidos, lerNumero, totalCompra } from './compras'

describe('compras', () => {
  it('lê números em pt-BR', () => {
    expect(lerNumero('1.234,50')).toBe(1234.5)
    expect(lerNumero('2.5')).toBe(2.5)
    expect(lerNumero('')).toBeNull()
    expect(lerNumero('abc')).toBeNull()
  })

  it('soma o custo da compra', () => {
    expect(
      totalCompra([
        { insumo_id: 'a', quantidade: '2', custo: '10,50' },
        { insumo_id: 'b', quantidade: '1', custo: '' },
        { insumo_id: 'c', quantidade: '1', custo: '4' },
      ]),
    ).toBeCloseTo(14.5)
  })

  it('valida os itens antes de enviar', () => {
    expect(itensValidos([{ insumo_id: '', quantidade: '', custo: '' }]).erro).toMatch(/ao menos/)
    expect(itensValidos([{ insumo_id: 'a', quantidade: '0', custo: '1' }]).erro).toMatch(/quantidade/)
    expect(
      itensValidos([
        { insumo_id: 'a', quantidade: '1', custo: '1' },
        { insumo_id: 'a', quantidade: '2', custo: '1' },
      ]).erro,
    ).toMatch(/repetido/)
    expect(itensValidos([{ insumo_id: 'a', quantidade: '1,5', custo: '3' }])).toEqual({
      itens: [{ insumo_id: 'a', quantidade: '1.5', custo: '3.00' }],
      erro: null,
    })
  })

  it('usa a data no fuso da loja', () => {
    expect(hojeNoFuso('America/Sao_Paulo', new Date('2026-12-18T02:00:00Z'))).toBe('2026-12-17')
  })
})
