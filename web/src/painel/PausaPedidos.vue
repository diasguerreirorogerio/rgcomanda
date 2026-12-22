<script setup lang="ts">
/** Cozinha cheia: segura por alguns minutos os pedidos do cliente (QR e online). */
import { computed, onBeforeUnmount, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarHora } from '@/shared/formato'

const props = defineProps<{ ate: string | null }>()
const emit = defineEmits<{ mudou: [ate: string | null] }>()

const minutos = ref(15)
const ocupado = ref(false)
const erro = ref('')
const agora = ref(Date.now())
const relogio = setInterval(() => (agora.value = Date.now()), 5000)
onBeforeUnmount(() => clearInterval(relogio))

const pausado = computed(() => !!props.ate && new Date(props.ate).getTime() > agora.value)

async function definir(min: number): Promise<void> {
  if (ocupado.value) return
  ocupado.value = true
  erro.value = ''
  try {
    const r = await api<{ pausada_ate: string | null }>('/painel/pausa', {
      method: 'PUT',
      json: { minutos: min },
    })
    agora.value = Date.now()
    emit('mudou', r.pausada_ate)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível mudar a pausa.'
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <div class="pausa" :class="{ ligada: pausado }" role="group" aria-label="Pausar pedidos do cliente">
    <template v-if="pausado">
      <strong role="status">⏸ Pedidos do cliente pausados até {{ formatarHora(ate!) }}</strong>
      <button type="button" class="primario" :disabled="ocupado" @click="definir(0)">
        Voltar a receber
      </button>
    </template>
    <template v-else>
      <select v-model.number="minutos" aria-label="Tempo da pausa">
        <option :value="10">10 min</option>
        <option :value="15">15 min</option>
        <option :value="30">30 min</option>
        <option :value="60">1 hora</option>
      </select>
      <button
        type="button"
        :disabled="ocupado"
        title="Segura os pedidos do QR Code e do link online. A equipe continua lançando."
        @click="definir(minutos)"
      >
        ⏸ Pausar pedidos
      </button>
    </template>
    <span v-if="erro" class="erro" role="alert">⚠ {{ erro }}</span>
  </div>
</template>

<style scoped>
.pausa {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
}
.ligada {
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
  border: 1px solid var(--cor-aviso-borda);
  border-radius: var(--raio);
  padding: 0.25rem 0.75rem;
}
.erro {
  color: var(--cor-erro);
}
</style>
