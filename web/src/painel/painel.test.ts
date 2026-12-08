import { describe, expect, it } from 'vitest'
import {
  alertaDoPedido,
  formatarQtd,
  haQuanto,
  minutosDesde,
  textoTempo,
  type PedidoPainel,
} from './painel'

const agora = Date.parse('2026-05-10T12:00:00Z')
const pedido = (min: number, status: PedidoPainel['status'] = 'recebido'): PedidoPainel => ({
  id: 'p',
  numero: 1,
  status,
  origem: 'qr',
  ponto: { tipo: 'mesa', identificador: 'Mesa 01' },
  nome_cliente: null,
  observacao: null,
  criado_em: new Date(agora - min * 60_000).toISOString(),
  preparo_em: null,
  pronto_em: null,
  setores: ['chapa'],
  itens: [],
})

describe('painel', () => {
  it('alerta amarelo e vermelho pelo tempo, nunca em pronto', () => {
    expect(alertaDoPedido(pedido(9), agora, 10, 20)).toBe('normal')
    expect(alertaDoPedido(pedido(10), agora, 10, 20)).toBe('atencao')
    expect(alertaDoPedido(pedido(25, 'em_preparo'), agora, 10, 20)).toBe('atrasado')
    expect(alertaDoPedido(pedido(60, 'pronto'), agora, 10, 20)).toBe('normal')
  })

  it('tempo decorrido legível', () => {
    expect(minutosDesde(pedido(7).criado_em, agora)).toBe(7)
    expect(textoTempo(0)).toBe('agora')
    expect(textoTempo(12)).toBe('12 min')
    expect(textoTempo(75)).toBe('1 h 15 min')
    expect(haQuanto(0)).toBe('agora')
    expect(haQuanto(5)).toBe('há 5 min')
  })

  it('quantidade por unidade e por peso', () => {
    const base = { id: 'i', nome: 'X', adicionais: [], observacao: null, setor_preparo: 'chapa' }
    expect(formatarQtd({ ...base, quantidade: '2.000', unidade: 'un' })).toBe('2×')
    expect(formatarQtd({ ...base, quantidade: '0.450', unidade: 'kg' })).toBe('0,45 kg')
  })
})
