import { describe, expect, it } from 'vitest'
import { BRAND, RODAPE } from './brand'

describe('marca', () => {
  it('centraliza nome do produto e da empresa', () => {
    expect(BRAND.produto).toBe('RG Comanda')
    expect(BRAND.empresa).toBe('RG Connect')
    expect(RODAPE).toBe('RG Comanda · uma solução RG Connect')
  })
})
