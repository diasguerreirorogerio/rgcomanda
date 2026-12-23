/** Tempo sem pedir, aviso de sangria e tela que não apaga. */
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { semPedirHa, type SessaoResumo } from '@/atendente/salao'
import type { Turno } from '@/caixa/caixa'
import TurnoCaixa from '@/caixa/TurnoCaixa.vue'
import { useTelaAcesa } from '@/shared/telaAcesa'

afterEach(() => vi.unstubAllGlobals())

it('avisa mesa sem pedir só a partir de 30 min e com a conta aberta', () => {
  const agora = Date.now()
  const s = (min: number, extra = {}) =>
    ({
      status: 'aberta',
      parada: false,
      ultimo_pedido_em: new Date(agora - min * 60_000).toISOString(),
      ...extra,
    }) as SessaoResumo
  expect(semPedirHa(s(29), agora)).toBeNull()
  expect(semPedirHa(s(42), agora)).toBe(42)
  expect(semPedirHa(s(42, { status: 'conta_solicitada' }), agora)).toBeNull()
  expect(semPedirHa(s(500, { parada: true }), agora)).toBeNull()
  expect(semPedirHa(undefined, agora)).toBeNull()
})

it('aviso de gaveta cheia abre a sangria com o valor sugerido', async () => {
  const turno = {
    id: 't',
    status: 'aberto',
    aberto_em: new Date().toISOString(),
    sangria_sugerida: '320.50',
    movimentos: [],
    resumo: {
      valor_abertura: '100.00',
      total_recebido: '320.50',
      dinheiro_esperado: '420.50',
      por_metodo: [],
    },
  } as unknown as Turno
  const w = mount(TurnoCaixa, { props: { turno, nomeLoja: 'P' } })
  await w.get('.aviso-gaveta button').trigger('click')
  expect((w.get('[name=valor-mov]').element as HTMLInputElement).value).toBe('320,50')
  expect((w.get('[name=motivo]').element as HTMLInputElement).value).not.toBe('')
  expect(w.find('.aviso-gaveta').exists()).toBe(false)
  await w.setProps({ turno: { ...turno, sangria_sugerida: null } })
  await w.findAll('.botoes button')[1].trigger('click')
  expect(w.find('.aviso-gaveta').exists()).toBe(false)
})

it('mantém a tela acesa, pede de novo ao voltar e solta ao sair', async () => {
  const release = vi.fn(async () => {})
  const request = vi.fn(async () => ({ release }))
  Object.defineProperty(navigator, 'wakeLock', { value: { request }, configurable: true })
  const w = mount({ setup: () => useTelaAcesa(), template: '<i />' })
  await flushPromises()
  document.dispatchEvent(new Event('visibilitychange'))
  await flushPromises()
  expect(request).toHaveBeenCalledTimes(2)
  w.unmount()
  expect(release).toHaveBeenCalled()
  document.dispatchEvent(new Event('visibilitychange'))
  expect(request).toHaveBeenCalledTimes(2)
  Reflect.deleteProperty(navigator, 'wakeLock')
})
