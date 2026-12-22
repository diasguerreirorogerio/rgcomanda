<script setup lang="ts">
/** O dono ou gerente escreve o recado que aparece nas telas da equipe. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { mensagem } from './gestao/util'

interface Recado {
  texto: string
  ate: string
  por: string
}

const atual = ref<Recado | null>(null)
const texto = ref('')
const dias = ref(1)
const erro = ref('')
const ok = ref('')
const ocupado = ref(false)

const dia = (iso: string) => iso.split('-').reverse().slice(0, 2).join('/')

onMounted(async () => {
  try {
    atual.value = (await api<{ recado?: Recado | null }>('/painel/recado'))?.recado ?? null
  } catch (e) {
    erro.value = mensagem(e)
  }
})

async function enviar(novo: string): Promise<void> {
  erro.value = ''
  ok.value = ''
  ocupado.value = true
  try {
    const r = await api<{ recado: Recado | null }>('/admin/recado', {
      method: 'PUT',
      json: { texto: novo, dias: dias.value },
    })
    atual.value = r.recado
    texto.value = ''
    ok.value = novo
      ? 'Recado enviado. Aparece nas telas da equipe em até 2 minutos.'
      : 'Recado retirado.'
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <section class="recado-card" aria-labelledby="t-recado">
    <h2 id="t-recado">Recado para a equipe</h2>
    <p v-if="atual" class="atual">
      📌 <strong>{{ atual.texto }}</strong>
      <small> até {{ dia(atual.ate) }} · {{ atual.por }}</small>
      <button type="button" :disabled="ocupado" @click="enviar('')">Tirar recado</button>
    </p>
    <form @submit.prevent="enviar(texto.trim())">
      <label>
        {{ atual ? 'Trocar por' : 'Recado' }}
        <input v-model="texto" name="recado" maxlength="280" placeholder="Ex.: Sem salmão hoje" />
      </label>
      <label>
        Mostrar por
        <select v-model.number="dias" name="recado-dias">
          <option :value="1">só hoje</option>
          <option :value="3">3 dias</option>
          <option :value="7">7 dias</option>
          <option :value="30">30 dias</option>
        </select>
      </label>
      <button type="submit" class="primario" :disabled="ocupado || !texto.trim()">Enviar</button>
    </form>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
  </section>
</template>

<style scoped>
form {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  align-items: flex-end;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
label:first-child {
  flex: 1 1 260px;
}
.atual {
  overflow-wrap: anywhere;
}
small {
  color: var(--cor-texto-suave);
}
.ok {
  color: var(--cor-sucesso);
}
.erro {
  color: var(--cor-erro);
}
</style>
