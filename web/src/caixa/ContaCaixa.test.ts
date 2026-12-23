/** Dividir pelo nome de quem pediu, e a recarga em tempo real sem apagar o valor. */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ContaCaixa from './ContaCaixa.vue'
import type { Conta } from './caixa'

let enviado: unknown = null
beforeEach(() => {
  setActivePinia(createPinia())
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      if (!url.endsWith('/divisao/itens')) return new Response('null')
      enviado = JSON.parse(init.body as string)
      return new Response(JSON.stringify({ valor: '26.40', descricao: 'Pão' }))
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

const pedido = (n: number, nome: string, total: string) => ({
  id: `p${n}`,
  numero: n,
  status: 'entregue',
  origem: 'qr',
  total,
  observacao: null,
  nome_cliente: nome,
  criado_em: new Date().toISOString(),
  itens: [
    {
      id: `i${n}`,
      nome: `Item ${n}`,
      quantidade: '1.000',
      unidade: 'un',
      adicionais: [],
      total,
      status: 'normal',
    },
  ],
})
const conta = (pendente: string) =>
  ({
    id: 's1',
    status: 'aberta',
    nome_cliente: 'Ana',
    pessoas: 2,
    aberta_em: new Date().toISOString(),
    subtotal: '41.00',
    taxa_servico: '4.10',
    desconto: '0.00',
    total: '45.10',
    total_pago: '0.00',
    pendente,
    cobrar_taxa: true,
    chamados: [],
    ponto: { id: 'm1', tipo: 'mesa', identificador: 'Mesa 01' },
    pagamentos: [],
    pix_modo: null,
    pedidos: [pedido(1, 'Ana', '17.00'), pedido(2, 'Beto', '24.00')],
  }) as unknown as Conta

it('cobra os itens de quem pediu e mantém o valor quando a conta recarrega', async () => {
  const w = mount(ContaCaixa, {
    props: { conta: conta('45.10'), turnoAberto: true, nomeLoja: 'Padaria' },
  })
  const valor = () => (w.get('.pagamento input').element as HTMLInputElement).value
  const botao = (t: string) => w.findAll('button').find((b) => b.text().includes(t))!
  expect(valor()).toBe('45,10')
  await botao('Por itens').trigger('click')
  await botao('👤 Beto').trigger('click')
  await flushPromises()
  expect(enviado).toEqual({ itens: ['i2'] })
  expect(valor()).toBe('26,40')

  await w.setProps({ conta: conta('45.10') }) // aviso em tempo real, mesmo saldo
  expect(valor()).toBe('26,40')
  await w.setProps({ conta: conta('18.70') }) // o saldo mudou: volta ao que falta
  expect(valor()).toBe('18,70')
})
