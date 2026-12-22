<script setup lang="ts">
/** Recado da gerência no topo das telas internas. "Ok, li" esconde neste aparelho. */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from './api'
import { gravar, ler } from './armazenamento'

interface Recado {
  id: string
  texto: string
  por: string
}

const CHAVE = 'rgc:recado-lido'
const recado = ref<Recado | null>(null)
const lido = ref(ler(CHAVE))

async function carregar(): Promise<void> {
  try {
    recado.value = (await api<{ recado?: Recado | null }>('/painel/recado'))?.recado ?? null
  } catch {
    /* sem conexão: mantém o que já estava na tela */
  }
}

function marcarLido(): void {
  if (!recado.value) return
  lido.value = recado.value.id
  gravar(CHAVE, recado.value.id)
}

let relogio: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  void carregar()
  relogio = setInterval(() => {
    if (!document.hidden) void carregar()
  }, 120_000)
})
onBeforeUnmount(() => {
  if (relogio) clearInterval(relogio)
})
</script>

<template>
  <div v-if="recado && recado.id !== lido" class="recado" role="status">
    <p>
      📌 <strong>{{ recado.texto }}</strong> <small>{{ recado.por }}</small>
    </p>
    <button type="button" @click="marcarLido">Ok, li</button>
  </div>
</template>

<style scoped>
.recado {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 20px;
  background: var(--cor-aviso-fundo);
  border-bottom: 1px solid var(--cor-aviso-borda);
}
p {
  margin: 0;
  overflow-wrap: anywhere;
}
small {
  color: var(--cor-texto-suave);
}
button {
  flex-shrink: 0;
}
@media print {
  .recado {
    display: none;
  }
}
</style>
