/** Parte da quantidade, contagem de cédulas, checklist e curva ABC. */
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import MoverItens from '@/atendente/MoverItens.vue'
import type { Mesa } from '@/atendente/salao'
import ContagemCedulas from '@/caixa/ContagemCedulas.vue'
import type { Pedido } from '@/cliente/tipos'
import ChecklistView from '@/shared/ChecklistView.vue'
import AbcCard from './AbcCard.vue'
import ChecklistCard from './ChecklistCard.vue'

const json = (corpo: unknown, status = 200) =>
  new Response(JSON.stringify(corpo), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
const texto = (t: string) => t.replace(/\u00a0/g, ' ')
const link = { RouterLink: { template: '<a><slot /></a>' } }

beforeEach(() => {
  setActivePinia(createPinia())
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

it('passa só parte da quantidade; por peso vai inteiro', async () => {
  const item = (id: string, quantidade: string, unidade = 'un') => ({
    id,
    nome: id,
    status: 'normal',
    quantidade,
    unidade,
    total: '10.00',
    adicionais: [],
  })
  const pedidos = [
    {
      id: 'p',
      numero: 1,
      status: 'recebido',
      itens: [item('cerveja', '3.000'), item('frios', '2.500', 'kg')],
    },
  ] as unknown as Pedido[]
  const mesas = [
    { id: 'm2', tipo: 'mesa', identificador: 'Mesa 02', sessoes: [] },
  ] as unknown as Mesa[]
  const w = mount(MoverItens, { props: { pedidos, mesas, pontoId: 'm1', ocupado: false } })
  for (const c of w.findAll('input[type=checkbox]')) await c.setValue(true)
  expect(w.findAll('.quantas')).toHaveLength(1)
  await w.get('.quantas select').setValue('1')
  await w.get('select[name=destino]').setValue('m2')
  await w.get('form').trigger('submit')
  expect(w.emitted('mover')).toEqual([['m2', ['cerveja', 'frios'], { cerveja: '1' }]])
})

it('soma notas e moedas sem erro de centavo', async () => {
  const w = mount(ContagemCedulas)
  await w.get('[name="cedula-50.00"]').setValue(2)
  await w.get('[name="cedula-0.10"]').setValue(3)
  expect(texto(w.text())).toContain('Soma: R$ 100,30')
  expect(w.emitted('mudou')!.at(-1)).toEqual(['100.30', { '50.00': 2, '0.10': 3 }])
})

it('equipe marca a tarefa e vê quem fez; se falhar, a caixa volta', async () => {
  const lista = (feito: boolean) => ({
    dia: '2026-03-02',
    abertura: [
      {
        id: 't1',
        texto: 'Ligar o forno',
        feito,
        por: feito ? 'Bia' : null,
        em: feito ? '2026-03-02T11:00:00Z' : null,
      },
    ],
    fechamento: [],
  })
  let falha = true
  const f = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method !== 'PUT') return json(url.includes('checklist') ? lista(false) : {})
    if (falha) return json({ erro: 'x', mensagem: 'Sem conexão agora.' }, 500)
    return json(lista(true))
  })
  vi.stubGlobal('fetch', f)
  const w = mount(ChecklistView, {
    global: { stubs: { ...link, AreaInterna: { template: '<div><slot /></div>' } } },
  })
  await flushPromises()
  const caixa = w.get<HTMLInputElement>('input[type=checkbox]')
  await caixa.setValue(true)
  await flushPromises()
  expect(caixa.element.checked).toBe(false)
  expect(w.text()).toContain('Sem conexão agora.')
  falha = false
  await caixa.setValue(true)
  await flushPromises()
  expect(w.text()).toContain('1 de 1')
  expect(w.text()).toContain('Bia')
})

it('gerente edita as tarefas, uma por linha', async () => {
  const f = vi.fn(async (_url: string, _init?: RequestInit) =>
    json({ abertura: [], fechamento: [] }),
  )
  vi.stubGlobal('fetch', f)
  const w = mount(ChecklistCard, { global: { stubs: link } })
  await flushPromises()
  await w.get('button').trigger('click')
  await w.get('[name=abertura]').setValue(' Ligar o forno \n\nConferir o gelo')
  await w.get('form').trigger('submit')
  await flushPromises()
  expect(JSON.parse(String(f.mock.calls.at(-1)![1]!.body))).toEqual({
    abertura: ['Ligar o forno', 'Conferir o gelo'],
    fechamento: [],
  })
  expect(w.text()).toContain('Checklist salvo.')
})

it('curva ABC mostra a classe escolhida', async () => {
  const l = (classe: 'A' | 'C', produto: string, total: string) => ({
    classe,
    produto,
    categoria: 'X',
    quantidade: '1',
    total,
    participacao_pct: '50.0',
  })
  const w = mount(AbcCard, {
    props: { linhas: [l('A', 'Burger', '90.00'), l('C', 'Chá', '0.00')] },
  })
  expect(w.get('tbody').text()).toContain('Burger')
  expect(w.get('tbody').text()).not.toContain('Chá')
  await w.findAll('.classes button')[2].trigger('click')
  expect(w.get('tbody').text()).toContain('Chá')
})
