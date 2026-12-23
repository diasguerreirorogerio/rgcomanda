/** Mesa certa para o grupo e "serve N pessoas". */
import { expect, it } from 'vitest'
import { mesasPara, type Mesa } from '@/atendente/salao'
import { textoServe, type Produto } from '@/cliente/tipos'

const mesa = (id: string, lugares: number | null, ocupada = false) =>
  ({ id, lugares, sessoes: ocupada ? [{ id: 's' }] : [] }) as unknown as Mesa

it('sugere as mesas livres onde o grupo cabe, da menor para a maior', () => {
  const todas = [mesa('8', 8), mesa('4', 4), mesa('4x', 4, true), mesa('2', 2), mesa('?', null)]
  expect(mesasPara(todas, 3).map((m) => m.id)).toEqual(['4', '8'])
  expect(mesasPara(todas, 9)).toEqual([])
})

it('escreve quantas pessoas o prato serve', () => {
  const p = (serve_pessoas?: number | null) => ({ serve_pessoas }) as Produto
  expect(textoServe(p(1))).toBe('Serve 1 pessoa')
  expect(textoServe(p(3))).toBe('Serve 3 pessoas')
  expect(textoServe(p(null))).toBe('')
})
