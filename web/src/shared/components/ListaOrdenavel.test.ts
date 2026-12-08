import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ListaOrdenavel from './ListaOrdenavel.vue'

const itens = [
  { id: 'a', nome: 'A' },
  { id: 'b', nome: 'B' },
  { id: 'c', nome: 'C' },
]

function montar() {
  return mount(ListaOrdenavel, {
    props: { itens, rotulo: (i: { id: string }) => itens.find((x) => x.id === i.id)!.nome },
    slots: { default: '<template #default="{ item }">{{ item.nome }}</template>' },
  })
}

describe('ListaOrdenavel', () => {
  it('botões ↑/↓ emitem a nova ordem', async () => {
    const w = montar()
    await w.get('button[aria-label="Mover B para cima"]').trigger('click')
    await w.get('button[aria-label="Mover B para baixo"]').trigger('click')
    expect(w.emitted('reordenar')).toEqual([[['b', 'a', 'c']], [['a', 'c', 'b']]])
  })

  it('primeiro não sobe e último não desce', () => {
    const w = montar()
    expect(w.get('button[aria-label="Mover A para cima"]').attributes('disabled')).toBeDefined()
    expect(w.get('button[aria-label="Mover C para baixo"]').attributes('disabled')).toBeDefined()
  })

  it('arrastar e soltar reordena', async () => {
    const w = montar()
    const li = w.findAll('li')
    await li[0].trigger('dragstart')
    await li[2].trigger('drop')
    expect(w.emitted('reordenar')).toEqual([[['b', 'c', 'a']]])
  })
})
