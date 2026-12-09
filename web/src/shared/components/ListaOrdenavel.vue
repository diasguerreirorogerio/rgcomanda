<script setup lang="ts" generic="T extends { id: string }">
/**
 * Lista reordenável: arrastar com o mouse (HTML5 drag-and-drop) ou usar os
 * botões ↑/↓, que funcionam no toque e no teclado. Emite a nova ordem de ids.
 */
import { ref } from 'vue'

const props = defineProps<{ itens: T[]; rotulo: (item: T) => string }>()
const emit = defineEmits<{ reordenar: [ids: string[]] }>()

const arrastando = ref<number | null>(null)
const alvo = ref<number | null>(null)

function mover(de: number, para: number) {
  if (para < 0 || para >= props.itens.length || de === para) return
  const ids = props.itens.map((i) => i.id)
  const [movido] = ids.splice(de, 1)
  ids.splice(para, 0, movido)
  emit('reordenar', ids)
}

function soltar(indice: number) {
  if (arrastando.value !== null) mover(arrastando.value, indice)
  arrastando.value = alvo.value = null
}
</script>

<template>
  <ul class="lista">
    <li
      v-for="(item, i) in itens"
      :key="item.id"
      :class="{ arrastando: arrastando === i, alvo: alvo === i && arrastando !== i }"
      draggable="true"
      @dragstart="arrastando = i"
      @dragover.prevent="alvo = i"
      @dragleave="alvo = alvo === i ? null : alvo"
      @drop.prevent="soltar(i)"
      @dragend="arrastando = alvo = null"
    >
      <span class="alca" aria-hidden="true">⠿</span>
      <div class="conteudo"><slot :item="item" :indice="i" /></div>
      <span class="setas">
        <button
          type="button"
          :disabled="i === 0"
          :aria-label="`Mover ${rotulo(item)} para cima`"
          @click="mover(i, i - 1)"
        >
          ↑
        </button>
        <button
          type="button"
          :disabled="i === itens.length - 1"
          :aria-label="`Mover ${rotulo(item)} para baixo`"
          @click="mover(i, i + 1)"
        >
          ↓
        </button>
      </span>
    </li>
  </ul>
</template>

<style scoped>
.lista {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 0.25rem;
}
li {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.25rem 0.5rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  background: var(--cor-fundo);
}
li.arrastando {
  opacity: 0.4;
}
li.alvo {
  border-color: var(--cor-primaria);
  box-shadow: 0 -3px 0 var(--cor-primaria);
}
.alca {
  cursor: grab;
  color: var(--cor-texto-suave);
}
.conteudo {
  flex: 1;
  min-width: 0;
}
.setas {
  display: flex;
  gap: 0.25rem;
}
.setas button {
  padding: 0;
}
</style>
