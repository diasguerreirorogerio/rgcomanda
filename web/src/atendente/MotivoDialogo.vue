<script setup lang="ts">
/** Pede o motivo de um cancelamento ou cortesia (obrigatório, regra 6.2). */
import { computed, nextTick, onMounted, ref } from 'vue'

withDefaults(
  defineProps<{
    titulo: string
    texto?: string
    acao: string
    ocupado: boolean
    sugestoes?: string[]
  }>(),
  {
    texto: undefined,
    sugestoes: () => ['Cliente desistiu', 'Lançado errado', 'Produto acabou', 'Pedido falso'],
  },
)
const emit = defineEmits<{ cancelar: []; confirmar: [motivo: string] }>()

const motivo = ref('')
const campo = ref<HTMLTextAreaElement | null>(null)
const valido = computed(() => motivo.value.trim().length >= 3)

function enviar(): void {
  if (valido.value) emit('confirmar', motivo.value.trim())
}

onMounted(() => nextTick(() => campo.value?.focus()))
</script>

<template>
  <div class="fundo" @click.self="emit('cancelar')" @keydown.esc="emit('cancelar')">
    <form class="caixa" role="dialog" aria-modal="true" :aria-label="titulo" @submit.prevent="enviar">
      <h2>{{ titulo }}</h2>
      <p v-if="texto">{{ texto }}</p>
      <div class="sugestoes">
        <button v-for="s in sugestoes" :key="s" type="button" @click="motivo = s">{{ s }}</button>
      </div>
      <label>
        Motivo
        <textarea ref="campo" v-model="motivo" maxlength="200" rows="2" required />
      </label>
      <div class="botoes">
        <button type="button" @click="emit('cancelar')">Voltar</button>
        <button type="submit" class="perigo" :disabled="!valido || ocupado">{{ acao }}</button>
      </div>
    </form>
  </div>
</template>

<style scoped>
.fundo {
  position: fixed;
  inset: 0;
  background: rgb(0 0 0 / 45%);
  display: flex;
  align-items: flex-end;
  justify-content: center;
  z-index: 40;
}
.caixa {
  background: var(--cor-fundo);
  width: min(32rem, 100%);
  border-radius: 1rem 1rem 0 0;
  padding: 1rem;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
h2 {
  margin: 0;
  font-size: 1.125rem;
}
p {
  margin: 0;
  color: var(--cor-texto-suave);
}
.sugestoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem;
}
.sugestoes button {
  font-size: 0.875rem;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  font-weight: 600;
}
textarea {
  font: inherit;
  padding: 0.5rem;
}
.botoes {
  display: flex;
  justify-content: flex-end;
  gap: 0.5rem;
}
.perigo {
  background: var(--cor-erro);
  color: #fff;
  border-color: var(--cor-erro);
  font-weight: 600;
}
</style>
