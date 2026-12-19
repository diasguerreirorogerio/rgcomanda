<script setup lang="ts">
/** QR Pix com copia-e-cola e contagem regressiva (cliente e caixa). */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { formatarReais } from '@/shared/formato'
import { copiarTexto, formatarContagem, segundosRestantes, type PixInfo } from './pix'

const props = defineProps<{ pix: PixInfo }>()

const agora = ref(Date.now())
const copiado = ref(false)
const campo = ref<HTMLTextAreaElement | null>(null)
let relogio: ReturnType<typeof setInterval> | null = null

const restante = computed(() => segundosRestantes(props.pix.expira_em, agora.value))

async function copiar(): Promise<void> {
  if (!props.pix.copia_cola) return
  copiado.value = await copiarTexto(props.pix.copia_cola)
  if (!copiado.value) campo.value?.select()
  else setTimeout(() => (copiado.value = false), 3000)
}

onMounted(() => (relogio = setInterval(() => (agora.value = Date.now()), 1000)))
onBeforeUnmount(() => relogio && clearInterval(relogio))
</script>

<template>
  <div class="qr-pix">
    <p class="valor">{{ formatarReais(pix.valor) }}</p>
    <template v-if="pix.status === 'pendente' && pix.qr_base64">
      <img
        :src="`data:image/png;base64,${pix.qr_base64}`"
        alt="QR Code Pix"
        width="220"
        height="220"
      />
      <p class="tempo" :class="{ acabando: restante < 60 }" role="timer" aria-live="off">
        <template v-if="restante > 0">Expira em {{ formatarContagem(restante) }}</template>
        <template v-else>Tempo esgotado</template>
      </p>
      <label class="copia">
        <span>Pix copia e cola</span>
        <textarea ref="campo" readonly rows="3" :value="pix.copia_cola ?? ''" @focus="campo?.select()" />
      </label>
      <button type="button" class="primario" @click="copiar">
        {{ copiado ? '✓ Código copiado' : 'Copiar código Pix' }}
      </button>
    </template>
  </div>
</template>

<style scoped>
.qr-pix {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.5rem;
}
.valor {
  font-size: 1.5rem;
  font-weight: 700;
  margin: 0;
}
img {
  image-rendering: pixelated;
  border: 1px solid var(--cor-borda);
  border-radius: 8px;
  background: #fff;
}
.tempo {
  margin: 0;
  font-variant-numeric: tabular-nums;
  color: var(--cor-texto-suave);
}
.tempo.acabando {
  color: var(--cor-erro);
  font-weight: 600;
}
.copia {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  font-size: 0.875rem;
  text-align: left;
}
textarea {
  width: 100%;
  font-family: monospace;
  font-size: 0.75rem;
  word-break: break-all;
  resize: none;
}
button {
  width: 100%;
  min-height: var(--toque-min);
}
</style>
