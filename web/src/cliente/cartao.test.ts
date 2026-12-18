import { describe, expect, it } from 'vitest'
import { checkoutSeguro, idiomaInicial } from './cartao'

describe('cartão online do cliente', () => {
  it('só aceita checkout https ou o próprio site', () => {
    const origem = 'https://comanda.exemplo.com.br'
    expect(checkoutSeguro('https://www.mercadopago.com.br/checkout/v1/redirect?pref_id=1', origem)).toMatch(
      /^https:\/\/www\.mercadopago/,
    )
    expect(checkoutSeguro('javascript:alert(1)', origem)).toBeNull()
    expect(checkoutSeguro('http://outro.site/pagar', origem)).toBeNull()
    expect(checkoutSeguro('http://localhost:5173/m/x?pagamento=1', origem)).toContain('localhost')
    expect(checkoutSeguro(null, origem)).toBeNull()
  })
})

describe('idioma do cardápio', () => {
  it('usa o salvo, depois o do celular, depois português', () => {
    expect(idiomaInicial(['pt', 'en', 'es'], 'es', ['en-US'])).toBe('es')
    expect(idiomaInicial(['pt', 'en'], null, ['en-US', 'pt-BR'])).toBe('en')
    expect(idiomaInicial(['pt', 'en'], 'es', ['fr-FR'])).toBe('pt')
    expect(idiomaInicial(['pt'], null, ['en-US'])).toBe('pt')
  })
})
