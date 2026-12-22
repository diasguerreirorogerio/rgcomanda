<script setup lang="ts">
/** Checklist da equipe: tarefas de abertura e fechamento de hoje. */
import { onMounted, ref } from 'vue'
import AreaInterna from '@/shared/components/AreaInterna.vue'
import { api, ErroApi } from '@/shared/api'
import { formatarHora } from '@/shared/formato'

interface Tarefa {
  id: string
  texto: string
  feito: boolean
  por: string | null
  em: string | null
}
interface Situacao {
  dia: string
  abertura: Tarefa[]
  fechamento: Tarefa[]
}

const situacao = ref<Situacao | null>(null)
const erro = ref('')
const ocupado = ref(false)
const LISTAS = [
  { id: 'abertura', nome: 'Abertura' },
  { id: 'fechamento', nome: 'Fechamento' },
] as const

const feitas = (t: Tarefa[]) => t.filter((i) => i.feito).length

async function carregar(): Promise<void> {
  try {
    situacao.value = await api<Situacao>('/painel/checklist')
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar o checklist.'
  }
}

async function marcar(t: Tarefa, caixa: HTMLInputElement): Promise<void> {
  ocupado.value = true
  erro.value = ''
  try {
    situacao.value = await api<Situacao>(`/painel/checklist/${t.id}`, {
      method: 'PUT',
      json: { feito: !t.feito },
    })
  } catch (e) {
    caixa.checked = t.feito
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível marcar. Tente de novo.'
  } finally {
    ocupado.value = false
  }
}

onMounted(carregar)
</script>

<template>
  <AreaInterna titulo="Checklist" cartao>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <template v-if="situacao">
      <p v-if="!situacao.abertura.length && !situacao.fechamento.length" class="vazio">
        Nenhuma tarefa cadastrada. O gerente monta a lista no início da Administração.
      </p>
      <template v-for="l in LISTAS" :key="l.id">
        <section v-if="situacao[l.id].length" :aria-labelledby="`t-${l.id}`">
          <h2 :id="`t-${l.id}`">
            {{ l.nome }}
            <small>{{ feitas(situacao[l.id]) }} de {{ situacao[l.id].length }}</small>
          </h2>
          <label v-for="t in situacao[l.id]" :key="t.id" :class="{ feito: t.feito }">
            <input
              type="checkbox"
              :checked="t.feito"
              :disabled="ocupado"
              @change="marcar(t, $event.target as HTMLInputElement)"
            />
            <span>{{ t.texto }}</span>
            <small v-if="t.feito && t.em">{{ t.por ?? '' }} {{ formatarHora(t.em) }}</small>
          </label>
        </section>
      </template>
      <p v-if="situacao.abertura.length || situacao.fechamento.length" class="vazio">
        A lista recomeça às 5h da manhã.
      </p>
    </template>
  </AreaInterna>
</template>

<style scoped>
section + section {
  margin-top: 1.5rem;
}
h2 {
  display: flex;
  gap: 0.75rem;
  align-items: baseline;
}
label {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  min-height: 48px;
  border-bottom: 1px solid var(--cor-borda);
}
label span {
  flex: 1;
  overflow-wrap: anywhere;
}
.feito span {
  text-decoration: line-through;
}
input {
  width: 1.375rem;
  height: 1.375rem;
}
small,
.vazio {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
</style>
