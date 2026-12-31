<script setup lang="ts">
/** Quem deve no fiado, e o recebimento da dívida no turno aberto. */
import { computed, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { formatarReais } from '@/shared/formato'
import { METODOS, type ClienteFiado } from './caixa'

defineProps<{ turnoAberto: boolean }>()
const emit = defineEmits<{ recebido: [] }>()

const FORMAS = METODOS.filter((m) => m.id !== 'voucher')
const aberto = ref(false)
const clientes = ref<ClienteFiado[]>([])
const carregado = ref(false)
const busca = ref('')
const escolhido = ref<ClienteFiado | null>(null)
const valorTexto = ref('')
const metodo = ref('dinheiro')
const erro = ref<string | null>(null)
const ok = ref<string | null>(null)
const ocupado = ref(false)

const devedores = computed(() => {
  const b = busca.value.trim().toLocaleLowerCase('pt-BR')
  return clientes.value.filter(
    (c) => Number(c.saldo) > 0 && c.nome.toLocaleLowerCase('pt-BR').includes(b),
  )
})

function falha(e: unknown): void {
  erro.value = e instanceof ErroApi ? e.message : 'Não foi possível concluir.'
}

async function carregar(): Promise<void> {
  try {
    clientes.value = await api<ClienteFiado[]>('/caixa/fiado')
    carregado.value = true
  } catch (e) {
    falha(e)
  }
}

function alternar(): void {
  aberto.value = !aberto.value
  erro.value = ok.value = null
  escolhido.value = null
  if (aberto.value) void carregar()
}

function escolher(c: ClienteFiado): void {
  escolhido.value = c
  valorTexto.value = paraTexto(c.saldo)
  metodo.value = 'dinheiro'
  erro.value = ok.value = null
}

async function receber(): Promise<void> {
  const c = escolhido.value
  const valor = paraDecimal(valorTexto.value)
  if (!c || ocupado.value) return
  if (!valor || Number(valor) <= 0) return void (erro.value = 'Informe o valor.')
  ocupado.value = true
  erro.value = null
  try {
    const r = await api<ClienteFiado>(`/caixa/fiado/${c.id}/receber`, {
      method: 'POST',
      json: { valor, metodo: metodo.value, saldo: c.saldo },
    })
    ok.value =
      `Recebido ${formatarReais(valor)} de ${c.nome}. ` +
      (Number(r.saldo) > 0 ? `Ainda deve ${formatarReais(r.saldo)}.` : 'Dívida quitada.')
    escolhido.value = null
    emit('recebido')
  } catch (e) {
    falha(e)
    escolhido.value = null // a dívida pode ter mudado: escolhe de novo com o valor atual
  } finally {
    ocupado.value = false
    await carregar()
  }
}
</script>

<template>
  <section class="fiado" aria-labelledby="t-fiado">
    <button type="button" class="titulo" :aria-expanded="aberto" @click="alternar">
      <h2 id="t-fiado">📒 Receber fiado</h2>
      <span aria-hidden="true">{{ aberto ? '▲' : '▼' }}</span>
    </button>
    <div v-if="aberto">
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
      <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
      <p v-if="!turnoAberto">Abra o caixa para receber.</p>
      <input v-model="busca" type="search" placeholder="Buscar cliente" aria-label="Buscar cliente do fiado" />
      <p v-if="carregado && !devedores.length">Ninguém devendo.</p>
      <ul>
        <li v-for="c in devedores" :key="c.id">
          <span><strong>{{ c.nome }}</strong> deve {{ formatarReais(c.saldo) }}</span>
          <button
            type="button"
            :disabled="!turnoAberto"
            :aria-pressed="escolhido?.id === c.id"
            :aria-label="`Receber de ${c.nome}`"
            @click="escolher(c)"
          >
            Receber
          </button>
          <form v-if="escolhido?.id === c.id" @submit.prevent="receber">
            <label>
              Valor
              <input v-model="valorTexto" name="valor-recebido-fiado" inputmode="decimal" maxlength="12" />
            </label>
            <label>
              Pago com
              <select v-model="metodo" name="metodo-fiado">
                <option v-for="m in FORMAS" :key="m.id" :value="m.id">{{ m.nome }}</option>
              </select>
            </label>
            <button type="submit" class="primario" :disabled="ocupado">Confirmar recebimento</button>
          </form>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.fiado {
  margin: 0 0 1rem;
  background: var(--cor-fundo);
  border: 1px solid var(--cor-borda);
  border-radius: 8px;
  padding: 0.5rem 0.75rem;
}
.titulo {
  display: flex;
  width: 100%;
  justify-content: space-between;
  align-items: center;
  background: none;
  border: 0;
  padding: 0;
  min-height: var(--toque-min);
  color: var(--cor-texto);
  cursor: pointer;
}
h2 {
  font-size: 1.125rem;
  margin: 0;
}
ul {
  list-style: none;
  padding: 0;
  margin: 0;
}
li {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  justify-content: space-between;
  align-items: center;
  padding: 0.5rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
form {
  flex-basis: 100%;
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: flex-end;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
input,
select,
li button {
  min-height: var(--toque-min);
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.ok {
  color: var(--cor-sucesso);
}
</style>
