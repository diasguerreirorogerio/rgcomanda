<script setup lang="ts">
/** Cupom de desconto na conta aberta. O servidor valida e calcula o desconto. */
import { ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import type { Sessao } from './tipos'

const props = defineProps<{ token: string; sessao: Sessao; cabecalhos: Record<string, string> }>()
const emit = defineEmits<{ atualizada: [Sessao] }>()

const aberto = ref(false)
const codigo = ref('')
const ocupado = ref(false)
const erro = ref<string | null>(null)

async function enviar(valor: string | null): Promise<void> {
  if (ocupado.value) return
  ocupado.value = true
  erro.value = null
  try {
    const s = await api<Sessao>(`/publico/${encodeURIComponent(props.token)}/cupom`, {
      method: 'POST',
      json: { codigo: valor },
      headers: props.cabecalhos,
    })
    codigo.value = ''
    emit('atualizada', s)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível usar o cupom.'
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <section class="cupom" aria-label="Cupom de desconto">
    <p v-if="sessao.cupom_codigo" class="aplicado">
      🏷 Cupom <strong>{{ sessao.cupom_codigo }}</strong> aplicado
      <button type="button" :disabled="ocupado" @click="enviar(null)">Tirar</button>
    </p>
    <button v-else-if="!aberto" type="button" class="link" @click="aberto = true">Tenho um cupom</button>
    <form v-else @submit.prevent="codigo.trim() && enviar(codigo.trim())">
      <label for="cupom-codigo">Tem um cupom?</label>
      <div class="linha">
        <input
          id="cupom-codigo"
          v-model="codigo"
          maxlength="30"
          autocomplete="off"
          autocapitalize="characters"
          placeholder="Código do cupom"
        />
        <button type="submit" :disabled="ocupado || !codigo.trim()">Usar</button>
      </div>
    </form>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
  </section>
</template>

<style scoped>
.cupom {
  margin: 0.75rem 0;
}
.linha {
  display: flex;
  gap: 0.5rem;
}
.linha input {
  flex: 1;
  text-transform: uppercase;
}
.aplicado {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.link {
  background: none;
  border: none;
  text-decoration: underline;
  color: var(--cor-primaria-escura, inherit);
  min-height: 44px;
}
.erro {
  color: var(--cor-erro);
}
</style>
