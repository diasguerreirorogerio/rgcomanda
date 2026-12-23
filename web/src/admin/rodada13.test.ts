/** Conta por pessoa e ordem da cozinha com pedido urgente. */
import { expect, it } from 'vitest'
import { porPessoa } from '@/cliente/porPessoa'
import type { Pedido } from '@/cliente/tipos'
import { ordenarFila, type PedidoPainel } from '@/painel/painel'

const pedido = (nome: string | null, itens: [string, string, string?][], status = 'recebido') =>
  ({
    status,
    nome_cliente: nome,
    itens: itens.map(([id, total, st]) => ({ id, total, status: st ?? 'normal' })),
  }) as unknown as Pedido

it('soma o que cada um pediu, sem os cancelados', () => {
  const r = porPessoa([
    pedido('Ana', [
      ['1', '10.10'],
      ['2', '99.00', 'cancelado'],
    ]),
    pedido('Beto', [['3', '5.00']]),
    pedido(' ana ', [['4', '0.20']]),
    pedido('Caio', [['5', '7.00']], 'cancelado'),
    pedido(null, [['6', '3.00']]),
  ])
  expect(r).toEqual([
    { nome: 'Ana', total: '10.30', itens: ['1', '4'] },
    { nome: 'Beto', total: '5.00', itens: ['3'] },
    { nome: 'Sem nome', total: '3.00', itens: ['6'] },
  ])
})

it('não separa quando só uma pessoa pediu', () => {
  expect(porPessoa([pedido('Ana', [['1', '10.00']]), pedido('ANA', [['2', '1.00']])])).toEqual([])
  expect(porPessoa([pedido(null, [['1', '10.00']])])).toEqual([])
})

it('urgente vai para o topo, menos depois de pronto', () => {
  const p = (id: string, status: string, urgente = false) =>
    ({ id, status, urgente }) as unknown as PedidoPainel
  const fila = [p('1', 'recebido'), p('2', 'pronto', true), p('3', 'recebido', true)]
  expect(ordenarFila(fila).map((x) => x.id)).toEqual(['3', '1', '2'])
})
