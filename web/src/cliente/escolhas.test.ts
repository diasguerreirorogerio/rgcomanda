import { describe, expect, it } from 'vitest'
import { alternar, corDoTexto, problemaNoGrupo, regraDoGrupo } from './escolhas'
import type { Grupo } from './tipos'

const grupo = (min: number, max: number): Grupo => ({
  id: 'g',
  nome: 'G',
  min_escolhas: min,
  max_escolhas: max,
  obrigatorio: min > 0,
  opcoes: [],
})

describe('escolhas de adicionais', () => {
  it('descreve a regra', () => {
    expect(regraDoGrupo(grupo(1, 1))).toBe('Obrigatório · escolha 1')
    expect(regraDoGrupo(grupo(0, 3))).toBe('Opcional · até 3')
    expect(regraDoGrupo(grupo(2, 4))).toBe('Obrigatório · de 2 a 4')
  })

  it('aponta o que falta', () => {
    expect(problemaNoGrupo(grupo(1, 1), 0)).toBe('Escolha uma opção')
    expect(problemaNoGrupo(grupo(2, 3), 1)).toBe('Escolha pelo menos 2')
    expect(problemaNoGrupo(grupo(0, 2), 3)).toBe('Escolha no máximo 2')
    expect(problemaNoGrupo(grupo(0, 2), 0)).toBeNull()
  })

  it('escolha única troca; múltipla respeita o máximo', () => {
    expect(alternar(grupo(1, 1), ['a'], 'b')).toEqual(['b'])
    expect(alternar(grupo(0, 2), ['a', 'b'], 'c')).toEqual(['a', 'b'])
    expect(alternar(grupo(0, 2), ['a', 'b'], 'a')).toEqual(['b'])
    expect(alternar(grupo(0, 2), ['a'], 'c')).toEqual(['a', 'c'])
  })

  it('escolhe texto com contraste sobre a cor da loja', () => {
    expect(corDoTexto('#C2410C')).toBe('#ffffff')
    expect(corDoTexto('#000000')).toBe('#ffffff')
    expect(corDoTexto('#FDE047')).toBe('#1c1917') // amarelo claro
    expect(corDoTexto('#ffffff')).toBe('#1c1917')
  })
})
