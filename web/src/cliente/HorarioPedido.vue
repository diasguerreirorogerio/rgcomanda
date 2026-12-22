<script setup lang="ts">
/** Pedido online: o quanto antes ou com dia e hora marcados. */
import { computed, ref, watch } from 'vue'
import { api } from '@/shared/api'
import { formatarHora } from '@/shared/formato'

interface Dia {
  data: string
  horarios: string[]
}

const props = defineProps<{
  token: string
  modalidade: 'retirada' | 'entrega'
  /** Loja fechada ou cozinha pausada: só com hora marcada. */
  soAgendado: boolean
  fuso?: string
}>()
/** Hora escolhida (ISO); `null` = o quanto antes; '' = falta escolher. */
const horario = defineModel<string | null>({ required: true })

const dias = ref<Dia[]>([])
const estado = ref<'carregando' | 'pronto' | 'erro'>('carregando')
const agendar = ref(props.soAgendado)
const diaSel = ref('')
const horas = computed(() => dias.value.find((d) => d.data === diaSel.value)?.horarios ?? [])

let pedido = 0
async function carregar(): Promise<void> {
  const n = ++pedido
  estado.value = 'carregando'
  try {
    const r = await api<Dia[]>(
      `/publico/${encodeURIComponent(props.token)}/agendamento?modalidade=${props.modalidade}`,
    )
    if (n !== pedido) return // trocou de modalidade no meio
    dias.value = r
    if (!r.some((d) => d.data === diaSel.value)) diaSel.value = r[0]?.data ?? ''
    if (horario.value && !horas.value.includes(horario.value)) horario.value = ''
    estado.value = 'pronto'
  } catch {
    if (n === pedido) estado.value = 'erro'
  }
}

watch(
  agendar,
  (sim) => {
    horario.value = sim ? '' : null
    if (sim) void carregar()
  },
  { immediate: true },
)
watch(
  () => props.modalidade,
  () => {
    if (agendar.value) void carregar()
  },
)
watch(
  () => props.soAgendado,
  (so) => {
    if (so) agendar.value = true
  },
)

function trocarDia(): void {
  horario.value = ''
}

/** "2026-01-06" → "ter., 06/01" (a data já é a da loja: não converte fuso). */
function rotuloDia(iso: string): string {
  return new Intl.DateTimeFormat('pt-BR', {
    timeZone: 'UTC',
    weekday: 'short',
    day: '2-digit',
    month: '2-digit',
  }).format(new Date(`${iso}T12:00:00Z`))
}
</script>

<template>
  <div class="quando">
    <div class="opcoes" role="radiogroup" aria-label="Para quando?">
      <label v-if="!soAgendado" :class="{ ativo: !agendar }">
        <input v-model="agendar" type="radio" :value="false" />
        O quanto antes
      </label>
      <label :class="{ ativo: agendar }">
        <input v-model="agendar" type="radio" :value="true" />
        🕒 Marcar horário
      </label>
    </div>
    <template v-if="agendar">
      <p v-if="estado === 'carregando'" class="nota" role="status">Buscando horários…</p>
      <p v-else-if="estado === 'erro'" class="nota" role="alert">
        Não foi possível buscar os horários.
        <button type="button" @click="carregar">Tentar de novo</button>
      </p>
      <p v-else-if="!dias.length" class="nota">Nenhum horário livre nos próximos dias.</p>
      <div v-else class="campos">
        <label>
          Dia
          <select v-model="diaSel" name="dia" @change="trocarDia">
            <option v-for="d in dias" :key="d.data" :value="d.data">{{ rotuloDia(d.data) }}</option>
          </select>
        </label>
        <label>
          Hora
          <select v-model="horario" name="hora">
            <option value="" disabled>Escolha</option>
            <option v-for="h in horas" :key="h" :value="h">{{ formatarHora(h, fuso) }}</option>
          </select>
        </label>
      </div>
    </template>
  </div>
</template>

<style scoped>
.quando {
  margin-top: 0.75rem;
}
.opcoes,
.campos {
  display: flex;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.campos {
  margin-top: 0.5rem;
}
.opcoes label {
  flex: 1;
  min-height: 44px;
  display: flex;
  align-items: center;
  gap: 0.5rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.5rem 0.75rem;
  cursor: pointer;
}
.opcoes label.ativo {
  border: 2px solid var(--cor-primaria);
  font-weight: 600;
}
.campos label {
  flex: 1;
  display: grid;
  gap: 0.25rem;
}
select {
  min-height: 44px;
  font: inherit;
}
.nota {
  margin: 0.5rem 0 0;
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
}
</style>
