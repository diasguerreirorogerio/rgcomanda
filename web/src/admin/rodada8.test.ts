/** Passar itens, troco, Wi-Fi, movimento e recado para a equipe. */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import MesasView from '@/atendente/MesasView.vue'
import MoverItens from '@/atendente/MoverItens.vue'
import { useSalao, type Mesa } from '@/atendente/salao'
import CarrinhoFolha from '@/cliente/CarrinhoFolha.vue'
import { useCarrinho } from '@/cliente/carrinho'
import type { ConfigOnline, DadosEntrega, Pedido } from '@/cliente/tipos'
import WifiCartao from '@/cliente/WifiCartao.vue'
import EntregaInfo from '@/shared/EntregaInfo.vue'
import RecadoEquipe from '@/shared/RecadoEquipe.vue'
import MovimentoCard from './MovimentoCard.vue'
import RecadoCard from './RecadoCard.vue'

const json = (corpo: unknown) =>
  new Response(JSON.stringify(corpo), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
const texto = (t: string) => t.replace(/\u00a0/g, ' ')

beforeEach(() => {
  setActivePinia(createPinia())
  localStorage.clear()
  sessionStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

describe('passar itens para outra mesa', () => {
  const item = (id: string, nome: string, status = 'normal') => ({
    id,
    nome,
    status,
    quantidade: '1.000',
    unidade: 'un',
    total: '10.00',
    adicionais: [],
  })
  const pedidos = [
    { id: 'p1', numero: 1, status: 'recebido', itens: [item('a', 'Café'), item('b', 'Bolo')] },
    { id: 'p2', numero: 2, status: 'recebido', itens: [item('c', 'Suco', 'cancelado')] },
    { id: 'p3', numero: 3, status: 'aguardando_confirmacao', itens: [item('d', 'Pão')] },
  ] as unknown as Pedido[]
  const mesas = [
    { id: 'm1', tipo: 'mesa', identificador: 'Mesa 01', sessoes: [{}] },
    { id: 'm2', tipo: 'mesa', identificador: 'Mesa 02', sessoes: [] },
    { id: 'm3', tipo: 'balcao', identificador: 'Balcão', sessoes: [] },
  ] as unknown as Mesa[]

  it('só oferece itens que podem ir e só outras mesas', async () => {
    const w = mount(MoverItens, { props: { pedidos, mesas, pontoId: 'm1', ocupado: false } })
    expect(w.findAll('input[type=checkbox]')).toHaveLength(2)
    expect(w.text()).not.toContain('Suco')
    expect(w.text()).not.toContain('Pão')
    expect(w.findAll('option').map((o) => o.text())).toEqual(['Escolha a mesa', 'Mesa 02 (livre)'])
    expect(w.get('button').attributes('disabled')).toBeDefined()
    await w.findAll('input[type=checkbox]')[1].setValue(true)
    await w.get('select').setValue('m2')
    expect(w.get('button').text()).toBe('Passar 1 item')
    await w.get('form').trigger('submit')
    expect(w.emitted('mover')).toEqual([['m2', ['b'], {}]])
  })
})

it('o mapa mostra o nome do garçom da mesa', () => {
  useSalao().mesas = [
    {
      id: 'm1',
      tipo: 'mesa',
      identificador: 'Mesa 01',
      status: 'ocupada',
      sessoes: [{ id: 's1', total: '10.00', chamados: [], garcom: { id: 'u1', nome: 'Rui' } }],
    },
  ] as unknown as Mesa[]
  const w = mount(MesasView, {
    global: { stubs: { RouterLink: { template: '<a><slot /></a>' } }, mocks: { $router: {} } },
  })
  expect(w.text()).toContain('👤 Rui')
  expect(w.text()).not.toContain('{')
})

describe('troco no pedido online', () => {
  const online = {
    retirada: true,
    entrega: false,
    bairros: [],
    pedido_minimo: '0.00',
    tempo_retirada_min: 20,
    tempo_entrega_min: 50,
    pagamento: 'na_entrega',
  } as unknown as ConfigOnline

  function montar(pagamento: string) {
    useCarrinho().$patch({
      itens: [
        {
          chave: 'x',
          produto_id: 'p',
          nome: 'Pão',
          unidade: 'un',
          preco_unitario: '7.00',
          quantidade: '1',
          opcoes: [],
          opcoes_nomes: [],
          observacao: '',
        },
      ],
    } as never)
    return mount(CarrinhoFolha, {
      props: {
        enviando: false,
        erro: null,
        errosItens: {},
        pedeNome: false,
        online: { ...online, pagamento } as ConfigOnline,
      },
    })
  }

  it('manda a forma e o troco com ponto decimal', async () => {
    const w = montar('na_entrega')
    await w.get('input[autocomplete=name]').setValue('Ana')
    await w.get('input[type=tel]').setValue('62999991234')
    expect(w.find('input[name=troco]').exists()).toBe(false)
    await w.get('select[name=pagar-com]').setValue('dinheiro')
    await w.get('input[name=troco]').setValue('abc')
    expect(w.text()).toContain('Informe o troco só com números')
    await w.get('input[name=troco]').setValue('50,00')
    await w.get('.acoes .primario').trigger('click')
    const enviado = w.emitted('enviar')![0][0] as DadosEntrega
    expect(enviado).toMatchObject({ pagar_com: 'dinheiro', troco_para: '50.00' })
  })

  it('não pergunta quando o pagamento é ao pedir', () => {
    expect(montar('pix').find('select[name=pagar-com]').exists()).toBe(false)
  })

  it('a equipe vê a forma e o troco', () => {
    const w = mount(EntregaInfo, {
      props: {
        entrega: {
          modalidade: 'retirada',
          nome: 'Ana',
          telefone: '62999991234',
          pagar_com: 'dinheiro',
          troco_para: '50.00',
        },
      },
    })
    expect(texto(w.text())).toContain('Paga em dinheiro · troco para R$ 50,00')
  })
})

describe('Wi-Fi da loja', () => {
  it('copia a senha; rede aberta não tem botão', async () => {
    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    const w = mount(WifiCartao, { props: { wifi: { nome: 'Padaria', senha: 'paozinho' } } })
    await w.get('button').trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith('paozinho')
    expect(w.get('button').text()).toContain('Copiada')
    const aberta = mount(WifiCartao, { props: { wifi: { nome: 'Padaria', senha: null } } })
    expect(aberta.find('button').exists()).toBe(false)
  })
})

describe('movimento por dia e hora', () => {
  it('mostra a hora mais cheia e o número em cada célula', () => {
    const w = mount(MovimentoCard, {
      props: {
        linhas: [
          { dia_semana: 1, dia: 'Segunda', hora: 8, pedidos: 2, media: '1.0', total: '20.00' },
          { dia_semana: 6, dia: 'Sábado', hora: 10, pedidos: 9, media: '4.5', total: '90.00' },
        ],
      },
    })
    expect(w.get('.pico').text()).toContain('sábado, às 10h')
    expect(w.findAll('thead th').map((t) => t.text())).toEqual(['Dia', '8h', '9h', '10h'])
    const sabado = w.findAll('tbody tr')[5].findAll('td')
    expect(sabado.map((t) => t.text())).toEqual(['', '', '4,5'])
    expect(texto(sabado[2].attributes('title')!)).toContain('9 no período, R$ 90,00')
  })
})

describe('recado para a equipe', () => {
  const recado = { id: 'r1', texto: 'Sem salmão hoje', por: 'Dona Maria', ate: '2026-12-22' }

  it('"Ok, li" esconde só aquele recado', async () => {
    let atual = recado
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => json({ recado: atual })),
    )
    const w = mount(RecadoEquipe)
    await flushPromises()
    expect(w.text()).toContain('Sem salmão hoje')
    await w.get('button').trigger('click')
    expect(w.find('.recado').exists()).toBe(false)
    w.unmount()
    atual = { ...recado, id: 'r2', texto: 'Reunião às 15h' }
    const outro = mount(RecadoEquipe)
    await flushPromises()
    expect(outro.text()).toContain('Reunião às 15h')
    outro.unmount()
  })

  it('o gerente envia e tira', async () => {
    const fetch = vi.fn(async (_: string, o?: RequestInit) =>
      json({ recado: o?.method === 'PUT' && JSON.parse(String(o.body)).texto ? recado : null }),
    )
    vi.stubGlobal('fetch', fetch)
    const w = mount(RecadoCard)
    await flushPromises()
    await w.get('input[name=recado]').setValue(' Sem salmão hoje ')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(JSON.parse(String(fetch.mock.calls[1][1]!.body))).toEqual({
      texto: 'Sem salmão hoje',
      dias: 1,
    })
    expect(w.get('.atual').text()).toContain('até 22/12')
    await w.get('.atual button').trigger('click')
    await flushPromises()
    expect(w.find('.atual').exists()).toBe(false)
  })
})
