import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import CarrinhoFolha from './CarrinhoFolha.vue'
import { useCarrinho } from './carrinho'
import type { ConfigOnline, Produto } from './tipos'

const burger: Produto = {
  id: 'p1',
  nome: 'Burger',
  descricao: null,
  preco: '20.00',
  unidade: 'un',
  foto_url: null,
  foto_thumb_url: null,
  disponivel: true,
  destaque: false,
  grupos: [],
  sugestoes: [],
}

const online: ConfigOnline = {
  retirada: true,
  entrega: true,
  bairros: [
    { nome: 'Centro', taxa: '5.00' },
    { nome: 'Setor Bueno', taxa: '8.50' },
  ],
  pedido_minimo: '25.00',
  tempo_retirada_min: 20,
  tempo_entrega_min: 45,
  pagamento: 'pix',
}

const texto = (w: { text: () => string }) => w.text().replace(/ /g, ' ')

function montar(qtd = '1') {
  const c = useCarrinho()
  c.iniciar('qr-online')
  c.adicionar(burger, qtd, [], '')
  return mount(CarrinhoFolha, {
    props: { enviando: false, erro: null, errosItens: {}, pedeNome: true, online },
  })
}

const enviar = (w: ReturnType<typeof montar>) =>
  w.findAll('.acoes button').find((b) => b.text() === 'Enviar pedido')!

beforeEach(() => {
  sessionStorage.clear()
  setActivePinia(createPinia())
})

describe('carrinho do pedido online', () => {
  it('bloqueia abaixo do pedido mínimo', async () => {
    const w = montar('1')
    expect(texto(w)).toContain('O pedido mínimo é de R$ 25,00')
    expect(enviar(w).attributes('disabled')).toBeDefined()
  })

  it('retirada pede nome e telefone e envia os dados', async () => {
    const w = montar('2')
    expect(w.text()).toContain('Informe seu nome.')
    await w.get('input[autocomplete=name]').setValue('Ana')
    await w.get('input[type=tel]').setValue('(62) 99999-1234')
    expect(texto(w)).toContain('R$ 40,00')
    await enviar(w).trigger('click')
    expect(w.emitted('enviar')![0][0]).toEqual({
      modalidade: 'retirada',
      nome: 'Ana',
      telefone: '(62) 99999-1234',
    })
  })

  it('entrega soma a taxa do bairro e exige endereço', async () => {
    const w = montar('2')
    await w.findAll('.modalidades input')[1].setValue(true)
    await w.get('input[autocomplete=name]').setValue('Bruno')
    await w.get('input[type=tel]').setValue('62988887777')
    expect(w.text()).toContain('Escolha o bairro.')
    await w.get('select').setValue('Setor Bueno')
    expect(w.text()).toContain('Informe o endereço.')
    await w.get('input[autocomplete=street-address]').setValue('Rua 10, 123')
    expect(texto(w)).toContain('Entrega')
    expect(texto(w)).toContain('R$ 48,50')
    expect(enviar(w).attributes('disabled')).toBeUndefined()
    await enviar(w).trigger('click')
    expect(w.emitted('enviar')![0][0]).toMatchObject({
      modalidade: 'entrega',
      bairro: 'Setor Bueno',
      endereco: 'Rua 10, 123',
      complemento: null,
    })
  })

  it('lembra os dados de contato na aba', async () => {
    const w = montar('2')
    await w.get('input[autocomplete=name]').setValue('Ana')
    w.unmount()
    setActivePinia(createPinia())
    const w2 = montar('2')
    expect((w2.get('input[autocomplete=name]').element as HTMLInputElement).value).toBe('Ana')
  })
})
