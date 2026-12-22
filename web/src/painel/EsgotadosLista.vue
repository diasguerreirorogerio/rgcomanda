<script setup lang="ts">
/** Acabou? A equipe tira o produto do cardápio na hora, por hoje ou sem previsão. */
import { computed, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarDataHora } from '@/shared/formato'
import PausaPedidos from './PausaPedidos.vue'

interface Item {
  id: string
  nome: string
  categoria: string | null
  disponivel: boolean
  volta_em: string | null
  por_estoque: boolean
}

const itens = ref<Item[]>([])
const pausa = ref<string | null>(null)
const busca = ref('')
const erro = ref('')
const carregando = ref(true)
const ocupado = ref<string | null>(null)

const semAcento = (t: string) =>
  t
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
const filtrados = computed(() => {
  const b = semAcento(busca.value.trim())
  return b ? itens.value.filter((i) => semAcento(i.nome).includes(b)) : itens.value
})
const esgotados = computed(() => filtrados.value.filter((i) => !i.disponivel))
const disponiveis = computed(() => filtrados.value.filter((i) => i.disponivel))

function mensagem(e: unknown): string {
  return e instanceof ErroApi ? e.message : 'Algo deu errado. Tente novamente.'
}

async function carregar(): Promise<void> {
  try {
    const [p, s] = await Promise.all([
      api<Item[]>('/painel/produtos'),
      api<{ pausada_ate: string | null }>('/painel/pausa'),
    ])
    itens.value = p
    pausa.value = s.pausada_ate
    erro.value = ''
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    carregando.value = false
  }
}

async function mudar(i: Item, disponivel: boolean, soHoje = true): Promise<void> {
  if (ocupado.value) return
  ocupado.value = i.id
  erro.value = ''
  try {
    const r = await api<Item>(`/painel/produtos/${i.id}/disponibilidade`, {
      method: 'PUT',
      json: { disponivel, so_hoje: soHoje },
    })
    Object.assign(i, r, { categoria: i.categoria })
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    ocupado.value = null
  }
}

function situacao(i: Item): string {
  if (i.por_estoque) return 'Acabou no estoque: volta quando repuser'
  return i.volta_em ? `Volta sozinho em ${formatarDataHora(i.volta_em)}` : 'Sem previsão de volta'
}

onMounted(carregar)
</script>

<template>
  <section class="esgotados">
    <PausaPedidos :ate="pausa" @mudou="pausa = $event" />
    <input v-model="busca" type="search" placeholder="Buscar produto" aria-label="Buscar produto" />
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="carregando">Carregando…</p>
    <template v-else>
      <h2>Esgotados ({{ esgotados.length }})</h2>
      <p v-if="!esgotados.length" class="suave">Nenhum produto esgotado.</p>
      <ul>
        <li v-for="i in esgotados" :key="i.id">
          <span class="nome">
            <strong>{{ i.nome }}</strong>
            <small>{{ situacao(i) }}</small>
          </span>
          <button type="button" class="primario" :disabled="ocupado === i.id" @click="mudar(i, true)">
            Voltou
          </button>
        </li>
      </ul>
      <h2>No cardápio</h2>
      <p v-if="!disponiveis.length" class="suave">Nenhum produto encontrado.</p>
      <ul>
        <li v-for="i in disponiveis" :key="i.id">
          <span class="nome">
            <strong>{{ i.nome }}</strong>
            <small>{{ i.categoria }}</small>
          </span>
          <button type="button" :disabled="ocupado === i.id" @click="mudar(i, false)">
            Acabou hoje
          </button>
          <button
            type="button"
            :disabled="ocupado === i.id"
            :aria-label="`${i.nome}: esgotado sem previsão de volta`"
            @click="mudar(i, false, false)"
          >
            Sem previsão
          </button>
        </li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.esgotados {
  display: grid;
  gap: 0.75rem;
}
h2 {
  font-size: 1.125rem;
  margin: 0.5rem 0 0;
}
ul {
  list-style: none;
  margin: 0;
  padding: 0;
}
li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  padding: 0.5rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.nome {
  flex: 1;
  min-width: 10rem;
  display: grid;
}
small,
.suave {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
  margin: 0;
}
</style>
