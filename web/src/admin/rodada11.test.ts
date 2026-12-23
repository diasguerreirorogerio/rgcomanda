/** Texto do chamado e folha de motivos. */
import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import ChamarGarcom from '@/cliente/ChamarGarcom.vue'
import { textoChamado } from '@/shared/chamado'

it('mostra o motivo do chamado, e só o básico quando não há', () => {
  expect(textoChamado({ tipo: 'garcom', motivo: 'limpar' })).toBe('Chamou o garçom: Limpar a mesa')
  expect(textoChamado({ tipo: 'garcom', motivo: null })).toBe('Chamou o garçom')
  expect(textoChamado({ tipo: 'garcom', motivo: 'novo_desconhecido' })).toBe('Chamou o garçom')
  expect(textoChamado({ tipo: 'conta' })).toBe('Pediu a conta')
})

it('dá para só chamar, escolher o motivo ou voltar', async () => {
  const w = mount(ChamarGarcom, { props: { ocupado: false } })
  await w.get('.so-chamar').trigger('click')
  await w.findAll('.motivos button')[0].trigger('click')
  await w.get('.voltar').trigger('click')
  expect(w.emitted('chamar')).toEqual([[null], ['talheres']])
  expect(w.emitted('fechar')).toHaveLength(1)
})
