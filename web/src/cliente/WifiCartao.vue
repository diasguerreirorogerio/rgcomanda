<script setup lang="ts">
/** Wi-Fi da loja, com botão para copiar a senha. */
import { ref } from 'vue'

const props = defineProps<{ wifi: { nome: string; senha: string | null } }>()
const copiado = ref(false)

async function copiar(): Promise<void> {
  try {
    await navigator.clipboard.writeText(props.wifi.senha ?? '')
    copiado.value = true
    setTimeout(() => (copiado.value = false), 2500)
  } catch {
    /* sem permissão: a senha está escrita ao lado */
  }
}
</script>

<template>
  <div class="wifi">
    <p>
      📶 Wi-Fi: <strong>{{ wifi.nome }}</strong>
      <template v-if="wifi.senha">
        · senha <strong class="senha">{{ wifi.senha }}</strong>
      </template>
    </p>
    <button v-if="wifi.senha" type="button" @click="copiar">
      {{ copiado ? '✓ Copiada' : 'Copiar senha' }}
    </button>
  </div>
</template>

<style scoped>
.wifi {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  margin: 0.75rem 1rem 0;
  padding: 0.25rem 0.75rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  font-size: 0.875rem;
}
p {
  margin: 0;
  overflow-wrap: anywhere;
}
.senha {
  user-select: all;
}
button {
  flex-shrink: 0;
  min-height: 44px;
}
</style>
