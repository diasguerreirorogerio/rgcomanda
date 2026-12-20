import { describe, expect, it } from 'vitest'
import type { Categoria, Produto } from '@/cliente/tipos'
import { aplicarFiltros, rotulos, temAlergenos } from './alergenos'

function produto(nome: string, alergenos: string[]): Produto {
  return {
    id: nome,
    nome,
    descricao: null,
    preco: '10.00',
    unidade: 'un',
    foto_url: null,
    foto_thumb_url: null,
    disponivel: true,
    destaque: false,
    grupos: [],
    sugestoes: [],
    alergenos,
  }
}

const cats: Categoria[] = [
  {
    id: 'c1',
    nome: 'Lanches',
    horario_disponivel: null,
    disponivel_agora: true,
    produtos: [
      produto('Pão', ['gluten', 'vegetariano']),
      produto('Salada', ['vegano']),
      produto('Queijo', ['leite']),
    ],
  },
  {
    id: 'c2',
    nome: 'Doces',
    horario_disponivel: null,
    disponivel_agora: true,
    produtos: [produto('Bolo', ['gluten', 'ovo', 'lactose'])],
  },
]

describe('alérgenos no cardápio', () => {
  it('filtra sem glúten e sem lactose', () => {
    const r = aplicarFiltros(cats, ['sem_gluten', 'sem_lactose'])
    expect(r.map((c) => c.produtos.map((p) => p.nome))).toEqual([['Salada']])
  })

  it('vegetariano inclui vegano; vegano só vegano', () => {
    expect(aplicarFiltros(cats, ['vegetariano'])[0].produtos.map((p) => p.nome)).toEqual(['Pão', 'Salada'])
    expect(aplicarFiltros(cats, ['vegano'])[0].produtos.map((p) => p.nome)).toEqual(['Salada'])
  })

  it('sem filtro devolve tudo e mostra rótulos', () => {
    expect(aplicarFiltros(cats, [])).toBe(cats)
    expect(temAlergenos(cats)).toBe(true)
    expect(rotulos(['gluten', 'xyz', 'vegano'])).toEqual(['Contém glúten', 'Vegano'])
  })
})
