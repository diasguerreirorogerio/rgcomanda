import { describe, expect, it } from 'vitest'
import { textoVersao } from './versao'

describe('textoVersao', () => {
  it('mostra o commit da build', () => {
    expect(textoVersao('3c067f0')).toBe('versão 3c067f0')
  })

  it('não mostra nada sem versão ou numa build sem versão', () => {
    expect(textoVersao('')).toBe('')
    expect(textoVersao('dev')).toBe('')
  })
})
