<script setup lang="ts">
/**
 * Outros caixas abertos na loja (um turno por operador). Gerente e dono podem
 * fechar o caixa de outro operador, por exemplo se ele saiu sem fechar.
 */
import { computed, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { paraDecimal } from '@/shared/dinheiro'
import { formatarHora, formatarReais } from '@/shared/formato'
import type { Turno } from './caixa'

const props = defineProps<{ turnos: Turno[]; podeFechar: boolean }>()
const emit = defineEmits<{ mudou: [] }>()

const fechando = ref<string | null>(null)
const contado = ref('')
const erro = ref<string | null>(null)
const ocupado = ref(false)
const valor = computed(() => paraDecimal(contado.value))

function iniciar(t: Turno): void {
  fechando.value = fechando.value === t.id ? null : t.id
  contado.value = ''
  erro.value = null
}

async function fechar(t: Turno): Promise<void> {
  if (!valor.value) return void (erro.value = 'Informe o dinheiro contado na gaveta.')
  ocupado.value = true
  erro.value = null
  try {
    await api(`/caixa/turnos/${t.id}/fechar`, { method: 'POST', json: { valor_contado: valor.value } })
    fechando.value = null
    emit('mudou')
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível fechar.'
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <section v-if="props.turnos.length" class="outros" aria-label="Outros caixas abertos">
    <strong>Outros caixas abertos</strong>
    <ul>
      <li v-for="t in props.turnos" :key="t.id">
        <span>
          {{ t.aberto_por ?? 'Operador' }} · desde {{ formatarHora(t.aberto_em) }} · gaveta ≈
          {{ formatarReais(t.resumo.dinheiro_esperado) }}
        </span>
        <button v-if="podeFechar" type="button" class="link" :aria-expanded="fechando === t.id" @click="iniciar(t)">
          fechar
        </button>
        <form v-if="fechando === t.id" class="fechar-outro" @submit.prevent="fechar(t)">
          <label>
            Dinheiro contado
            <input v-model="contado" inputmode="decimal" name="contado-outro" placeholder="0,00" />
          </label>
          <button type="submit" class="primario" :disabled="ocupado">Fechar caixa de {{ t.aberto_por }}</button>
        </form>
      </li>
    </ul>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
  </section>
</template>

<style scoped>
.outros {
  margin: 0.5rem 0;
  background: var(--cor-fundo);
  padding: 0.5rem 0.75rem;
  border: 1px dashed var(--cor-borda);
  border-radius: 8px;
  font-size: 0.9rem;
}
ul {
  list-style: none;
  margin: 0.3rem 0 0;
  padding: 0;
}
li {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
  min-height: 44px;
}
.fechar-outro {
  display: flex;
  gap: 0.5rem;
  align-items: end;
  flex-basis: 100%;
}
</style>
