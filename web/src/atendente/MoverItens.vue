<script setup lang="ts">
/** Passar itens para outra mesa: marca os itens, escolhe a mesa e confirma. */
import { computed, ref } from 'vue'
import { formatarReais } from '@/shared/formato'
import type { ItemPedido, Pedido } from '@/cliente/tipos'
import { numeroPedido, type Mesa } from './salao'

const props = defineProps<{ pedidos: Pedido[]; mesas: Mesa[]; pontoId: string; ocupado: boolean }>()
const emit = defineEmits<{
  mover: [pontoId: string, itens: string[], quantidades: Record<string, string>]
}>()

const marcados = ref<string[]>([])
const destino = ref('')
/** Quantas unidades vão; sem escolha, o item vai inteiro. */
const quantas = ref<Record<string, number>>({})

const ESPERANDO = ['cancelado', 'aguardando_confirmacao', 'aguardando_pagamento']
const itens = computed(() =>
  props.pedidos
    .filter((p) => !ESPERANDO.includes(p.status))
    .flatMap((p) =>
      p.itens.filter((i) => i.status !== 'cancelado').map((i) => ({ ...i, numero: p.numero })),
    ),
)
/** A conta pode mudar enquanto a pessoa escolhe: só vale o que ainda está nela. */
const escolhidos = computed(() => marcados.value.filter((m) => itens.value.some((i) => i.id === m)))
const destinos = computed(() =>
  props.mesas.filter((m) => m.tipo === 'mesa' && m.id !== props.pontoId),
)
const divisivel = (i: ItemPedido) => i.unidade === 'un' && Number(i.quantidade) > 1
/** A conta pode ter mudado: nunca manda mais do que há. */
const vai = (i: ItemPedido) => Math.min(quantas.value[i.id] ?? Infinity, Number(i.quantidade))
function mover(): void {
  const partes = itens.value
    .filter((i) => escolhidos.value.includes(i.id) && divisivel(i) && vai(i) < Number(i.quantidade))
    .map((i) => [i.id, String(vai(i))] as const)
  emit('mover', destino.value, escolhidos.value, Object.fromEntries(partes))
}
const qtd = (i: ItemPedido) =>
  i.unidade === 'kg' ? `${i.quantidade} kg` : `${Number(i.quantidade)}×`
</script>

<template>
  <form class="mover" @submit.prevent="mover">
    <p v-if="!itens.length" class="vazio">Nenhum item para passar.</p>
    <template v-else>
      <fieldset>
        <legend>Quais itens?</legend>
        <div v-for="i in itens" :key="i.id" class="item">
          <label>
            <input v-model="marcados" type="checkbox" :value="i.id" />
            <span>
              {{ qtd(i) }} {{ i.nome }} <small>#{{ numeroPedido(i.numero) }}</small>
            </span>
            <span class="preco">{{ formatarReais(i.total) }}</span>
          </label>
          <label v-if="divisivel(i) && marcados.includes(i.id)" class="quantas">
            Quantas vão?
            <select
              :value="vai(i)"
              @change="quantas[i.id] = Number(($event.target as HTMLSelectElement).value)"
            >
              <option v-for="n in Number(i.quantidade)" :key="n" :value="n">
                {{ n }}{{ n === Number(i.quantidade) ? ' (todas)' : '' }}
              </option>
            </select>
          </label>
        </div>
      </fieldset>
      <label class="destino">
        Para qual mesa?
        <select v-model="destino" name="destino" required>
          <option value="" disabled>Escolha a mesa</option>
          <option v-for="m in destinos" :key="m.id" :value="m.id">
            {{ m.identificador }}{{ m.sessoes.length ? ' (ocupada)' : ' (livre)' }}
          </option>
        </select>
      </label>
      <button type="submit" class="primario" :disabled="ocupado || !destino || !escolhidos.length">
        Passar {{ escolhidos.length || '' }} {{ escolhidos.length === 1 ? 'item' : 'itens' }}
      </button>
    </template>
  </form>
</template>

<style scoped>
.mover {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
fieldset {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  margin: 0;
}
fieldset label {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-height: 44px;
}
.quantas {
  margin-left: 1.75rem;
}
.preco {
  margin-left: auto;
}
.destino {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
small,
.vazio {
  color: var(--cor-texto-suave);
}
</style>
