import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import { useCarrinho } from './carrinho'
import type { Produto } from './tipos'

const produto = (extra: Partial<Produto> = {}): Produto => ({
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
  ...extra,
})
const bacon = { id: 'o1', nome: 'Bacon', preco_extra: '4.00' }

beforeEach(() => {
  sessionStorage.clear()
  setActivePinia(createPinia())
})

describe('carrinho', () => {
  it('soma itens iguais e separa adicionais diferentes', () => {
    const c = useCarrinho()
    c.iniciar('qr1')
    c.adicionar(produto(), '1', [bacon], '')
    c.adicionar(produto(), '2', [bacon], '')
    c.adicionar(produto(), '1', [], '')
    expect(c.itens).toHaveLength(2)
    expect(c.itens[0].quantidade).toBe('3')
    expect(c.itens[0].preco_unitario).toBe('24.00')
    expect(c.total).toBe('92.00') // 24 × 3 + 20
    expect(c.quantidadeItens).toBe(4)
  })

  it('em promoção, soma pelo preço promocional', () => {
    const c = useCarrinho()
    c.iniciar('qr1')
    c.adicionar(produto({ preco_promocional: '15.00', promocao: 'Happy hour' }), '2', [bacon], '')
    expect(c.total).toBe('38.00') // (15 + 4) × 2
  })

  it('kg calcula a prévia por peso', () => {
    const c = useCarrinho()
    c.iniciar('qr1')
    c.adicionar(produto({ id: 'kg', unidade: 'kg', preco: '69.90' }), '0.455', [], '')
    expect(c.total).toBe('31.80')
  })

  it('persiste por QR no sessionStorage', () => {
    const c = useCarrinho()
    c.iniciar('qr1')
    c.adicionar(produto(), '1', [], 'sem cebola')
    setActivePinia(createPinia())
    const d = useCarrinho()
    d.iniciar('qr1')
    expect(d.itens[0].observacao).toBe('sem cebola')
    setActivePinia(createPinia())
    const outro = useCarrinho()
    outro.iniciar('qr2')
    expect(outro.itens).toHaveLength(0)
  })

  it('reusa a chave de envio até o carrinho mudar', () => {
    const c = useCarrinho()
    c.iniciar('qr1')
    c.adicionar(produto(), '1', [], '')
    const k1 = c.chaveDoEnvio()
    expect(c.chaveDoEnvio()).toBe(k1)
    // recarregou a página no meio do envio: mesma chave
    setActivePinia(createPinia())
    const d = useCarrinho()
    d.iniciar('qr1')
    expect(d.chaveDoEnvio()).toBe(k1)
    d.alterarQuantidade(d.itens[0].chave, 1)
    expect(d.chaveDoEnvio()).not.toBe(k1)
  })

  it('monta o corpo sem preço (quem calcula é o servidor)', () => {
    const c = useCarrinho()
    c.iniciar('qr1')
    c.adicionar(produto(), '2', [bacon], ' bem passado ')
    c.definirNome(' Ana ')
    expect(c.corpoDoPedido()).toEqual({
      itens: [{ produto_id: 'p1', quantidade: '2', opcoes: ['o1'], observacao: 'bem passado' }],
      observacao: null,
      nome_cliente: 'Ana',
    })
  })

  it('aguenta sessionStorage corrompido', () => {
    sessionStorage.setItem('rgc:carrinho:qr1', '{quebrado')
    const c = useCarrinho()
    c.iniciar('qr1')
    expect(c.itens).toEqual([])
  })
})
