<script setup lang="ts">
/** Põe a conta (ou parte dela) no fiado de um cliente cadastrado. */
import { computed, ref, watch } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { formatarReais } from '@/shared/formato'
import { paraCentavos } from '@/cliente/centavos'
import type { ClienteFiado } from './caixa'

const props = defineProps<{ sessaoId: string; pendente: string }>()
const emit = defineEmits<{ pago: [] }>()

const aberto = ref(false)
const clientes = ref<ClienteFiado[] | null>(null)
const clienteId = ref('')
const valorTexto = ref('')
const erro = ref<string | null>(null)
const ocupado = ref(false)

const cliente = computed(() => clientes.value?.find((c) => c.id === clienteId.value) ?? null)
const passaDoLimite = computed(() => {
  const v = paraDecimal(valorTexto.value)
  const livre = cliente.value?.disponivel
  return !!v && livre != null && paraCentavos(v) > paraCentavos(livre)
})

watch(
  () => props.pendente,
  (v) => (valorTexto.value = paraTexto(v)),
  { immediate: true },
)

async function alternar(): Promise<void> {
  aberto.value = !aberto.value
  if (!aberto.value) return
  erro.value = null
  try {
    clientes.value = (await api<ClienteFiado[]>('/caixa/fiado')).filter((c) => c.ativo)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar os clientes.'
  }
}

async function vender(): Promise<void> {
  const valor = paraDecimal(valorTexto.value)
  if (!cliente.value) return void (erro.value = 'Escolha o cliente.')
  if (!valor || Number(valor) <= 0) return void (erro.value = 'Informe o valor.')
  if (ocupado.value) return
  ocupado.value = true
  erro.value = null
  try {
    await api(`/caixa/sessoes/${props.sessaoId}/fiado`, {
      method: 'POST',
      json: { cliente_id: cliente.value.id, valor },
    })
    aberto.value = false
    clienteId.value = ''
    emit('pago')
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível concluir.'
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <div class="fiado">
    <button type="button" :aria-expanded="aberto" @click="alternar">📒 Pôr no fiado</button>
    <template v-if="aberto">
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
      <p v-if="clientes && !clientes.length">
        Nenhum cliente de fiado. O gerente ou o dono cadastra em Admin, Fiado.
      </p>
      <form v-else-if="clientes" @submit.prevent="vender">
        <label>
          Cliente
          <select v-model="clienteId" name="cliente-fiado">
            <option value="">Escolha…</option>
            <option v-for="c in clientes" :key="c.id" :value="c.id">{{ c.nome }}</option>
          </select>
        </label>
        <label>
          Valor
          <input v-model="valorTexto" name="valor-fiado" inputmode="decimal" maxlength="12" />
        </label>
        <p v-if="cliente">
          Deve {{ formatarReais(cliente.saldo) }}.
          {{
            cliente.disponivel === null
              ? 'Sem limite.'
              : `Ainda pode comprar ${formatarReais(cliente.disponivel)}.`
          }}
        </p>
        <p v-if="passaDoLimite" class="erro" role="status">⚠ O valor passa do limite.</p>
        <button type="submit" class="primario" :disabled="ocupado || !cliente || passaDoLimite">
          Confirmar fiado
        </button>
      </form>
    </template>
  </div>
</template>

<style scoped>
.fiado {
  margin: 0.75rem 0;
}
form {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: flex-end;
  margin-top: 0.5rem;
}
form p {
  flex-basis: 100%;
  margin: 0;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
select,
input,
button {
  min-height: var(--toque-min);
}
input {
  width: 8rem;
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
</style>
