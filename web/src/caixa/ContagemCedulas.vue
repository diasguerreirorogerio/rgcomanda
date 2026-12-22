<script setup lang="ts">
/** Conta o dinheiro da gaveta por nota e moeda e devolve a soma. */
import { computed, ref, watch } from 'vue'
import { deCentavos, paraCentavos } from '@/cliente/centavos'
import { formatarReais } from '@/shared/formato'

const emit = defineEmits<{ mudou: [total: string, cedulas: Record<string, number>] }>()

const VALORES = [
  '200.00',
  '100.00',
  '50.00',
  '20.00',
  '10.00',
  '5.00',
  '2.00',
  '1.00',
  '0.50',
  '0.25',
  '0.10',
  '0.05',
]
const qtd = ref<Record<string, number | ''>>({})

const cedulas = computed(() =>
  Object.fromEntries(
    VALORES.map((v) => [v, Math.trunc(Number(qtd.value[v] || 0))] as const).filter(
      ([, n]) => n > 0,
    ),
  ),
)
const total = computed(() =>
  deCentavos(Object.entries(cedulas.value).reduce((s, [v, n]) => s + paraCentavos(v) * n, 0)),
)
watch(cedulas, () => emit('mudou', total.value, cedulas.value))
</script>

<template>
  <fieldset class="cedulas">
    <legend>Quantas de cada?</legend>
    <label v-for="v in VALORES" :key="v">
      <span>{{ formatarReais(v) }}</span>
      <input
        v-model.number="qtd[v]"
        type="number"
        min="0"
        max="9999"
        step="1"
        inputmode="numeric"
        :name="`cedula-${v}`"
        placeholder="0"
      />
    </label>
    <p role="status">
      Soma: <strong>{{ formatarReais(total) }}</strong>
    </p>
  </fieldset>
</template>

<style scoped>
.cedulas {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 0.375rem 1rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  margin: 0;
}
.cedulas label {
  display: flex;
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  font-weight: 400;
}
input {
  width: 4.5rem;
}
p {
  grid-column: 1 / -1;
  margin: 0.25rem 0 0;
}
</style>
