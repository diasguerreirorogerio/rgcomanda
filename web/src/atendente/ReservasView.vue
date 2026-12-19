<script setup lang="ts">
/**
 * Reservas do dia para o salão: confirma, troca a mesa, marca chegada,
 * não compareceu ou cancela, e lança reserva por telefone.
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarHora } from '@/shared/formato'
import { mensagemDeErro, useSalao } from './salao'

interface Reserva {
  id: string
  nome: string
  telefone: string
  pessoas: number
  inicio: string
  status: 'pendente' | 'confirmada' | 'chegou' | 'cancelada' | 'nao_veio'
  observacao: string | null
  origem?: string
  ponto_id?: string | null
  mesa?: string | null
}

const ROTULO: Record<Reserva['status'], string> = {
  pendente: 'A confirmar',
  confirmada: 'Confirmada',
  chegou: 'Chegou',
  cancelada: 'Cancelada',
  nao_veio: 'Não veio',
}

const salao = useSalao()
const dia = ref(new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Sao_Paulo' }).format(new Date()))
const reservas = ref<Reserva[]>([])
const ativo = ref(true)
const erro = ref<string | null>(null)
const ocupado = ref(false)
const novaAberta = ref(false)
const nova = reactive({ nome: '', telefone: '', pessoas: 2, hora: '20:00', ponto_id: '', observacao: '' })
const mesas = computed(() => salao.mesas.filter((m) => m.tipo === 'mesa'))

async function carregar(): Promise<void> {
  try {
    const r = await api<{ dia: string; ativo: boolean; reservas: Reserva[] }>(`/atendente/reservas?dia=${dia.value}`)
    reservas.value = r.reservas
    ativo.value = r.ativo
    erro.value = null
  } catch (e) {
    erro.value = mensagemDeErro(e)
  }
}

async function mudar(r: Reserva, dados: Record<string, unknown>): Promise<void> {
  if (ocupado.value) return
  ocupado.value = true
  try {
    await api(`/atendente/reservas/${r.id}`, { method: 'PATCH', json: dados })
    await carregar()
    void salao.carregar()
  } catch (e) {
    erro.value = mensagemDeErro(e)
  } finally {
    ocupado.value = false
  }
}

/** Hora no dia escolhido, sem fuso: o servidor lê no fuso da loja. */
function inicioIso(): string {
  return `${dia.value}T${nova.hora}:00`
}

async function criar(): Promise<void> {
  if (ocupado.value) return
  ocupado.value = true
  try {
    await api('/atendente/reservas', {
      method: 'POST',
      json: {
        nome: nova.nome,
        telefone: nova.telefone,
        pessoas: nova.pessoas,
        inicio: inicioIso(),
        ponto_id: nova.ponto_id || null,
        observacao: nova.observacao.trim() || null,
      },
    })
    Object.assign(nova, { nome: '', telefone: '', observacao: '', ponto_id: '' })
    novaAberta.value = false
    await carregar()
    void salao.carregar()
  } catch (e) {
    erro.value = mensagemDeErro(e)
  } finally {
    ocupado.value = false
  }
}

onMounted(() => {
  void carregar()
  if (!salao.mesas.length) void salao.carregar()
})
</script>

<template>
  <section class="reservas" aria-labelledby="t-reservas">
    <div class="cabeca">
      <h2 id="t-reservas">Reservas</h2>
      <input v-model="dia" type="date" aria-label="Dia" @change="carregar" />
      <button type="button" class="primario" @click="novaAberta = !novaAberta">+ Reserva</button>
    </div>
    <p v-if="!ativo" class="dica">As reservas pelo link estão desligadas. Ainda dá para lançar por telefone.</p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

    <form v-if="novaAberta" class="painel" @submit.prevent="criar">
      <label>Nome <input v-model="nova.nome" required minlength="2" maxlength="60" /></label>
      <label>Telefone <input v-model="nova.telefone" inputmode="tel" required minlength="10" /></label>
      <label>Pessoas <input v-model.number="nova.pessoas" type="number" min="1" max="99" required /></label>
      <label>Hora <input v-model="nova.hora" type="time" required /></label>
      <label>
        Mesa
        <select v-model="nova.ponto_id">
          <option value="">Escolher depois</option>
          <option v-for="m in mesas" :key="m.id" :value="m.id">{{ m.identificador }}</option>
        </select>
      </label>
      <label>Observação <input v-model="nova.observacao" maxlength="300" /></label>
      <button type="submit" class="primario" :disabled="ocupado">Salvar reserva</button>
    </form>

    <p v-if="!reservas.length" class="vazio">Nenhuma reserva neste dia.</p>
    <ul class="lista">
      <li v-for="r in reservas" :key="r.id" :class="r.status">
        <div>
          <strong>{{ formatarHora(r.inicio) }} · {{ r.nome }}</strong>
          <small> {{ r.pessoas }} pessoas · {{ ROTULO[r.status] }}<template v-if="r.mesa"> · {{ r.mesa }}</template></small>
          <small v-if="r.observacao" class="obs">{{ r.observacao }}</small>
          <a :href="`tel:${r.telefone}`" class="tel">{{ r.telefone }}</a>
        </div>
        <div v-if="['pendente', 'confirmada', 'nao_veio'].includes(r.status)" class="acoes">
          <select
            :value="r.ponto_id ?? ''"
            :aria-label="`Mesa de ${r.nome}`"
            :disabled="ocupado"
            @change="mudar(r, { ponto_id: ($event.target as HTMLSelectElement).value || null })"
          >
            <option value="">Sem mesa</option>
            <option v-for="m in mesas" :key="m.id" :value="m.id">{{ m.identificador }}</option>
          </select>
          <button v-if="r.status !== 'confirmada'" type="button" :disabled="ocupado" @click="mudar(r, { status: 'confirmada' })">
            Confirmar
          </button>
          <button v-if="r.status !== 'nao_veio'" type="button" class="primario" :disabled="ocupado" @click="mudar(r, { status: 'chegou' })">
            Chegou
          </button>
          <button v-if="r.status === 'confirmada'" type="button" :disabled="ocupado" @click="mudar(r, { status: 'nao_veio' })">
            Não veio
          </button>
          <button v-if="r.status !== 'nao_veio'" type="button" class="link" :disabled="ocupado" @click="mudar(r, { status: 'cancelada' })">
            Cancelar
          </button>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.cabeca {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
  justify-content: space-between;
}
h2 {
  margin: 0;
  font-size: 1.125rem;
}
.painel {
  display: grid;
  gap: 0.5rem;
  margin: 0.75rem 0;
}
.painel label {
  display: grid;
  gap: 0.25rem;
}
input,
select,
button {
  min-height: var(--toque-min);
}
.lista {
  list-style: none;
  padding: 0;
  margin: 0.75rem 0 0;
}
.lista li {
  display: grid;
  gap: 0.5rem;
  padding: 0.75rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.lista li.cancelada,
.lista li.nao_veio,
.lista li.chegou {
  opacity: 0.6;
}
.lista small {
  display: block;
  color: var(--cor-texto-suave);
}
.acoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.dica,
.vazio {
  color: var(--cor-texto-suave);
}
.link {
  background: none;
  border: 0;
  text-decoration: underline;
}
</style>
