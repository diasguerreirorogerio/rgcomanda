<script setup lang="ts">
/** Chamar o garçom, dizendo (se quiser) do que precisa: ele já vai com a mão cheia. */
import { nextTick, onMounted, ref } from 'vue'
import { MOTIVOS_CHAMADO, type MotivoChamado } from '@/shared/chamado'

defineProps<{ ocupado: boolean }>()
const emit = defineEmits<{ chamar: [motivo: MotivoChamado | null]; fechar: [] }>()
const primeiro = ref<HTMLButtonElement | null>(null)
onMounted(() => nextTick(() => primeiro.value?.focus()))
</script>

<template>
  <div class="fundo" @click.self="emit('fechar')" @keydown.esc="emit('fechar')">
    <div class="folha" role="dialog" aria-modal="true" aria-labelledby="t-chamar">
      <h2 id="t-chamar">Chamar o garçom</h2>
      <button
        ref="primeiro"
        type="button"
        class="primario so-chamar"
        :disabled="ocupado"
        @click="emit('chamar', null)"
      >
        🙋 Só chamar
      </button>
      <p>Ou diga do que precisa:</p>
      <div class="motivos">
        <button
          v-for="(rotulo, m) in MOTIVOS_CHAMADO"
          :key="m"
          type="button"
          :disabled="ocupado"
          @click="emit('chamar', m)"
        >
          {{ rotulo }}
        </button>
      </div>
      <button type="button" class="voltar" @click="emit('fechar')">Voltar</button>
    </div>
  </div>
</template>

<style scoped>
.fundo {
  position: fixed;
  inset: 0;
  z-index: 30;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  background: rgb(0 0 0 / 50%);
}
.folha {
  width: 100%;
  max-width: 480px;
  max-height: 90vh;
  overflow-y: auto;
  padding: 1rem 1rem calc(1rem + env(safe-area-inset-bottom));
  border-radius: 16px 16px 0 0;
  background: var(--cor-fundo, #fff);
}
h2 {
  margin: 0 0 0.75rem;
}
.motivos {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.5rem;
}
button {
  min-height: 48px;
}
.so-chamar,
.voltar {
  width: 100%;
}
.voltar {
  margin-top: 0.75rem;
}
</style>
