<script setup lang="ts">
/** Quem fez o quê na loja: cancelamentos, estornos, descontos, preços, caixa. */
import { computed, onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarDataHora } from '@/shared/formato'
import { baixarCsv, diasAtras, isoLocal, mensagem } from './gestao/util'

interface Item {
  id: string
  criado_em: string
  acao: string
  onde: string | null
  detalhes: string
  usuario: string
  importante: boolean
}

const GRUPOS = [
  { id: 'importantes', nome: 'Mais importantes' },
  { id: 'pedidos', nome: 'Pedidos' },
  { id: 'contas', nome: 'Contas e mesas' },
  { id: 'caixa', nome: 'Caixa e pagamentos' },
  { id: 'cardapio', nome: 'Cardápio e preços' },
  { id: 'estoque', nome: 'Estoque e contas a pagar' },
  { id: 'todos', nome: 'Tudo' },
]

const de = ref(diasAtras(6))
const ate = ref(isoLocal(new Date()))
const grupo = ref('importantes')
const usuario = ref('')
const usuarios = ref<{ id: string; nome: string }[]>([])
const itens = ref<Item[]>([])
const total = ref(0)
const porPagina = ref(50)
const pagina = ref(1)
const erro = ref('')
const carregando = ref(true)
/** Filtro da lista que está na tela (a paginação não pega um filtro pela metade). */
const consulta = ref('')

const paginas = computed(() => Math.max(1, Math.ceil(total.value / porPagina.value)))

function filtro(): string {
  const q = new URLSearchParams({ de: de.value, ate: ate.value, grupo: grupo.value })
  if (usuario.value) q.set('usuario_id', usuario.value)
  return q.toString()
}

async function carregar(p = 1): Promise<void> {
  erro.value = ''
  carregando.value = true
  try {
    if (p === 1) consulta.value = filtro()
    const r = await api<{ total: number; por_pagina: number; itens: Item[] }>(
      `/admin/historico?${consulta.value}&pagina=${p}`,
    )
    itens.value = r.itens
    total.value = r.total
    porPagina.value = r.por_pagina
    pagina.value = p
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    carregando.value = false
  }
}

async function csv(): Promise<void> {
  erro.value = ''
  try {
    await baixarCsv(
      `/admin/historico.csv?${filtro()}`,
      `rgcomanda-historico-${de.value}-a-${ate.value}.csv`,
    )
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(async () => {
  void carregar()
  try {
    usuarios.value = await api<{ id: string; nome: string }[]>('/admin/usuarios')
  } catch {
    // sem a lista, o filtro por pessoa só não aparece
  }
})
</script>

<template>
  <h2>Histórico de ações</h2>
  <p class="dica">Quem cancelou, estornou, deu desconto, mudou preço ou mexeu no caixa.</p>
  <form class="filtro" @submit.prevent="carregar()">
    <label>De <input v-model="de" type="date" required /></label>
    <label>Até <input v-model="ate" type="date" required /></label>
    <label>
      Mostrar
      <select v-model="grupo">
        <option v-for="g in GRUPOS" :key="g.id" :value="g.id">{{ g.nome }}</option>
      </select>
    </label>
    <label v-if="usuarios.length">
      Quem
      <select v-model="usuario">
        <option value="">Todos</option>
        <option v-for="u in usuarios" :key="u.id" :value="u.id">{{ u.nome }}</option>
      </select>
    </label>
    <button type="submit" class="primario">Ver</button>
    <button type="button" @click="csv">Baixar CSV</button>
  </form>
  <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
  <p v-if="carregando">Carregando…</p>
  <p v-else-if="!itens.length && !erro">Nada registrado neste período.</p>
  <div v-else class="rolagem">
    <table>
      <thead>
        <tr>
          <th>Quando</th>
          <th>O quê</th>
          <th>Onde</th>
          <th>Detalhes</th>
          <th>Quem</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="i in itens" :key="i.id">
          <td>{{ formatarDataHora(i.criado_em) }}</td>
          <td>
            <strong v-if="i.importante">{{ i.acao }}</strong>
            <template v-else>{{ i.acao }}</template>
          </td>
          <td>{{ i.onde ?? '—' }}</td>
          <td>{{ i.detalhes || '—' }}</td>
          <td>{{ i.usuario }}</td>
        </tr>
      </tbody>
    </table>
  </div>
  <nav v-if="paginas > 1" class="paginas" aria-label="Páginas">
    <button type="button" :disabled="pagina <= 1 || carregando" @click="carregar(pagina - 1)">
      ← Mais novos
    </button>
    <span>Página {{ pagina }} de {{ paginas }}</span>
    <button type="button" :disabled="pagina >= paginas || carregando" @click="carregar(pagina + 1)">
      Mais antigos →
    </button>
  </nav>
</template>

<style scoped>
.filtro {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 0.75rem;
  margin-bottom: 1rem;
}
.filtro label {
  display: grid;
  gap: 0.25rem;
}
.rolagem {
  overflow-x: auto;
}
td:first-child {
  white-space: nowrap;
}
.paginas {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  margin-top: 1rem;
}
.dica {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
}
</style>
