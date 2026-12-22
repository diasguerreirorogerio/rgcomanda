<script setup lang="ts">
/** Movimento por dia da semana e hora: média de pedidos, mais escuro = mais cheio.
 * O número fica na célula, então a leitura não depende da cor. */
import { computed } from 'vue'
import { formatarReais } from '@/shared/formato'

export interface Movimento {
  dia_semana: number
  dia: string
  hora: number
  pedidos: number
  media: string
  total: string
}

const props = defineProps<{ linhas: Movimento[] }>()
const DIAS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom']

const horas = computed(() => {
  const h = props.linhas.map((l) => l.hora)
  if (!h.length) return []
  const inicio = Math.min(...h)
  return Array.from({ length: Math.max(...h) - inicio + 1 }, (_, i) => inicio + i)
})
const mapa = computed(() => new Map(props.linhas.map((l) => [`${l.dia_semana}-${l.hora}`, l])))
const maximo = computed(() => Math.max(0, ...props.linhas.map((l) => Number(l.media))))
const pico = computed(() =>
  props.linhas.reduce<Movimento | null>(
    (m, l) => (!m || Number(l.media) > Number(m.media) ? l : m),
    null,
  ),
)

const numero = (m: string) => m.replace('.', ',').replace(',0', '')
/** Até 45% da cor da marca sobre o fundo: o texto continua legível. */
function fundo(l?: Movimento): string | undefined {
  if (!l || !maximo.value) return undefined
  const pct = Math.round(8 + (Number(l.media) / maximo.value) * 37)
  return `color-mix(in srgb, var(--cor-primaria) ${pct}%, transparent)`
}
const dica = (l: Movimento) =>
  `${l.dia}, ${l.hora}h: média de ${numero(l.media)} pedidos (${l.pedidos} no período, ${formatarReais(l.total)})`
</script>

<template>
  <p v-if="!linhas.length" class="vazio">Nenhum pedido no período.</p>
  <template v-else>
    <p v-if="pico" class="pico">
      Hora mais cheia: <strong>{{ pico.dia.toLowerCase() }}, às {{ pico.hora }}h</strong>, com média
      de {{ numero(pico.media) }} pedidos.
    </p>
    <div class="rolagem" tabindex="0" role="region" aria-label="Movimento por dia da semana e hora">
      <table>
        <caption>
          Média de pedidos por hora
        </caption>
        <thead>
          <tr>
            <th scope="col">Dia</th>
            <th v-for="h in horas" :key="h" scope="col">{{ h }}h</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(d, i) in DIAS" :key="d">
            <th scope="row">{{ d }}</th>
            <td
              v-for="h in horas"
              :key="h"
              :style="{ background: fundo(mapa.get(`${i + 1}-${h}`)) }"
              :title="mapa.has(`${i + 1}-${h}`) ? dica(mapa.get(`${i + 1}-${h}`)!) : undefined"
            >
              {{ mapa.has(`${i + 1}-${h}`) ? numero(mapa.get(`${i + 1}-${h}`)!.media) : '' }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </template>
</template>

<style scoped>
.rolagem {
  overflow-x: auto;
}
table {
  width: auto;
  border-collapse: separate;
  border-spacing: 2px;
  font-variant-numeric: tabular-nums;
}
caption {
  text-align: left;
  font-size: 0.8125rem;
  color: var(--cor-texto-suave);
}
th {
  font-weight: 600;
  font-size: 0.75rem;
  color: var(--cor-texto-suave);
  padding: 0.25rem;
}
td {
  min-width: 2.25rem;
  height: 2rem;
  text-align: center;
  font-size: 0.8125rem;
  color: var(--cor-texto);
  border-radius: 4px;
}
.pico {
  margin: 0 0 0.5rem;
}
.vazio {
  color: var(--cor-texto-suave);
}
</style>
