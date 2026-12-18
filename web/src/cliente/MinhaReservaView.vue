<script setup lang="ts">
/** Acompanhar ou cancelar a reserva pelo link (`/reserva/<token>`). */
import { computed, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarDataHora } from '@/shared/formato'

interface MinhaReserva {
  nome: string
  telefone: string
  pessoas: number
  inicio: string
  status: 'pendente' | 'confirmada' | 'chegou' | 'cancelada' | 'nao_veio'
  mesa: string | null
  observacao: string | null
  loja?: { nome: string; slug: string; fuso: string }
}

const props = defineProps<{ token: string }>()
const r = ref<MinhaReserva | null>(null)
const erro = ref('')
const naoAchou = ref(false)

const STATUS: Record<MinhaReserva['status'], string> = {
  pendente: 'Aguardando a loja confirmar',
  confirmada: 'Confirmada',
  chegou: 'Você chegou. Bom apetite!',
  cancelada: 'Cancelada',
  nao_veio: 'Não compareceu',
}
const ativa = computed(() => r.value?.status === 'pendente' || r.value?.status === 'confirmada')

async function carregar(): Promise<void> {
  try {
    r.value = await api<MinhaReserva>(`/publico/reservas/${props.token}`)
  } catch {
    naoAchou.value = true
  }
}

async function cancelar(): Promise<void> {
  if (!confirm('Cancelar a reserva?')) return
  erro.value = ''
  try {
    const novo = await api<MinhaReserva>(`/publico/reservas/${props.token}/cancelar`, {
      method: 'POST',
    })
    r.value = { ...novo, loja: r.value?.loja }
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível cancelar.'
  }
}

onMounted(carregar)
</script>

<template>
  <main class="reserva">
    <p v-if="naoAchou" class="aviso">Reserva não encontrada.</p>
    <template v-else-if="r">
      <h1>{{ r.loja?.nome }}</h1>
      <p class="status" :class="r.status">{{ STATUS[r.status] }}</p>
      <dl>
        <dt>Quando</dt>
        <dd>{{ formatarDataHora(r.inicio, r.loja?.fuso) }}</dd>
        <dt>Pessoas</dt>
        <dd>{{ r.pessoas }}</dd>
        <dt>Nome</dt>
        <dd>{{ r.nome }} · {{ r.telefone }}</dd>
        <template v-if="r.mesa">
          <dt>Mesa</dt>
          <dd>{{ r.mesa }}</dd>
        </template>
        <template v-if="r.observacao">
          <dt>Observação</dt>
          <dd>{{ r.observacao }}</dd>
        </template>
      </dl>
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
      <button v-if="ativa" type="button" @click="cancelar">Cancelar reserva</button>
      <p class="dica">Guarde este link para acompanhar a reserva.</p>
    </template>
  </main>
</template>

<style scoped>
.reserva {
  max-width: 28rem;
  margin: 0 auto;
  padding: 1.5rem 1rem;
}
.status {
  font-size: 1.25rem;
  font-weight: 600;
}
.status.confirmada,
.status.chegou {
  color: var(--cor-sucesso, #15803d);
}
.status.cancelada,
.status.nao_veio {
  color: var(--cor-texto-suave);
}
dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 0.25rem 1rem;
  margin: 1rem 0;
}
dt {
  color: var(--cor-texto-suave);
}
.dica {
  color: var(--cor-texto-suave);
  font-size: 0.875rem;
}
.erro {
  color: var(--cor-erro, #b91c1c);
}
.aviso {
  text-align: center;
  margin-top: 3rem;
}
</style>
