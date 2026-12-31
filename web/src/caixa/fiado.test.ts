/** Vender no fiado e receber a dívida. */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import FiadoCaixa from './FiadoCaixa.vue'
import FiadoConta from './FiadoConta.vue'

const joao = { id: 'c1', nome: 'João', saldo: '30.00', limite: '50.00', disponivel: '20.00', ativo: true }
const ana = { id: 'c2', nome: 'Ana', saldo: '0.00', limite: null, disponivel: null, ativo: true }
const bia = { id: 'c3', nome: 'Bia', saldo: '9.00', limite: null, disponivel: null, ativo: false }
let posts: { url: string; corpo: unknown }[]
let recusa: string | null

beforeEach(() => {
  setActivePinia(createPinia())
  posts = []
  recusa = null
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      if (init.method !== 'POST') return new Response(JSON.stringify([joao, ana, bia]))
      posts.push({ url, corpo: JSON.parse(init.body as string) })
      if (recusa) return new Response(JSON.stringify({ erro: 'x', mensagem: recusa }), { status: 409 })
      return new Response(JSON.stringify({ ...joao, saldo: '10.00' }))
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

it('põe a conta no fiado, respeitando o limite e o bloqueio', async () => {
  const w = mount(FiadoConta, { props: { sessaoId: 's1', pendente: '25.00' } })
  await w.get('button').trigger('click')
  await flushPromises()
  expect(w.findAll('option').map((o) => o.text())).toEqual(['Escolha…', 'João', 'Ana'])
  await w.get('select').setValue('c1')
  expect(w.text()).toContain('passa do limite')
  expect(w.get('[type=submit]').attributes('disabled')).toBeDefined()
  await w.get('input').setValue('20,00')
  await w.get('form').trigger('submit')
  await flushPromises()
  expect(posts).toEqual([
    { url: '/api/caixa/sessoes/s1/fiado', corpo: { cliente_id: 'c1', valor: '20.00' } },
  ])
  expect(w.emitted('pago')).toHaveLength(1)
})

it('recebe a dívida mandando o saldo que estava na tela', async () => {
  const w = mount(FiadoCaixa, { props: { turnoAberto: true } })
  await w.get('.titulo').trigger('click')
  await flushPromises()
  expect(w.findAll('li')).toHaveLength(2) // quem deve, mesmo bloqueado
  await w.get('[aria-label="Receber de João"]').trigger('click')
  await w.get('[name=valor-recebido-fiado]').setValue('20,00')
  await w.get('[name=metodo-fiado]').setValue('pix_balcao')
  await w.get('form').trigger('submit')
  await flushPromises()
  expect(posts).toEqual([
    {
      url: '/api/caixa/fiado/c1/receber',
      corpo: { valor: '20.00', metodo: 'pix_balcao', saldo: '30.00' },
    },
  ])
  expect(w.get('[role=status]').text()).toContain('Ainda deve')
  expect(w.emitted('recebido')).toHaveLength(1)

  recusa = 'A dívida mudou desde que a tela abriu.'
  await w.get('[aria-label="Receber de João"]').trigger('click')
  await w.get('form').trigger('submit')
  await flushPromises()
  expect(w.get('[role=alert]').text()).toContain('A dívida mudou')
  expect(w.emitted('recebido')).toHaveLength(1)
})

it('sem caixa aberto não recebe', async () => {
  const w = mount(FiadoCaixa, { props: { turnoAberto: false } })
  await w.get('.titulo').trigger('click')
  await flushPromises()
  expect(w.text()).toContain('Abra o caixa')
  expect(w.get('[aria-label="Receber de João"]').attributes('disabled')).toBeDefined()
})
