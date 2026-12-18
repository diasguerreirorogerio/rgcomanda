<script setup lang="ts">
/** Notas que os clientes deram depois de fechar a conta. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarDataHora } from '@/shared/formato'
import { mensagem } from './integracoes/util'

interface Avaliacao {
  id: string
  nota: number
  comentario: string | null
  ponto: string | null
  criado_em: string
}
interface Resposta {
  de: string
  ate: string
  resumo: { total: number; media: number | null; por_nota: Record<string, number> }
  avaliacoes: Avaliacao[]
}

function isoLocal(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
const hoje = new Date()
const de = ref(isoLocal(new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate() - 29)))
const ate = ref(isoLocal(hoje))
const nota = ref('')
const dados = ref<Resposta | null>(null)
const erro = ref('')

async function carregar(): Promise<void> {
  erro.value = ''
  try {
    const q = new URLSearchParams({ de: de.value, ate: ate.value })
    if (nota.value) q.set('nota', nota.value)
    dados.value = await api<Resposta>(`/admin/avaliacoes?${q}`)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function largura(n: number): string {
  const total = dados.value?.resumo.total || 0
  return total ? `${Math.round(((dados.value!.resumo.por_nota[String(n)] ?? 0) / total) * 100)}%` : '0%'
}

onMounted(carregar)
</script>

<template>
  <div class="admin-cartoes">
    <h2>Avaliações</h2>
    <form class="linha filtros" @submit.prevent="carregar">
      <label>De <input v-model="de" type="date" /></label>
      <label>Até <input v-model="ate" type="date" /></label>
      <label>
        Nota
        <select v-model="nota">
          <option value="">Todas</option>
          <option v-for="n in [5, 4, 3, 2, 1]" :key="n" :value="String(n)">{{ n }} estrela{{ n > 1 ? 's' : '' }}</option>
        </select>
      </label>
      <button type="submit">Ver</button>
    </form>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <template v-if="dados">
      <section class="cartao resumo" aria-label="Resumo">
        <p class="media">
          <strong>{{ dados.resumo.media !== null ? String(dados.resumo.media).replace('.', ',') : '–' }}</strong>
          de 5 · {{ dados.resumo.total }} avaliaç{{ dados.resumo.total === 1 ? 'ão' : 'ões' }}
        </p>
        <div v-for="n in [5, 4, 3, 2, 1]" :key="n" class="barra">
          <span>{{ n }} ★</span>
          <span class="trilho"><span class="cheio" :style="{ width: largura(n) }" /></span>
          <span>{{ dados.resumo.por_nota[String(n)] ?? 0 }}</span>
        </div>
      </section>
      <section class="cartao">
        <p v-if="!dados.avaliacoes.length" class="dica">Nenhuma avaliação no período.</p>
        <ul class="lista avaliacoes">
          <li v-for="a in dados.avaliacoes" :key="a.id">
            <span :aria-label="`${a.nota} de 5 estrelas`">{{ '★'.repeat(a.nota) }}{{ '☆'.repeat(5 - a.nota) }}</span>
            <small>{{ a.ponto ?? '' }} · {{ formatarDataHora(a.criado_em) }}</small>
            <p v-if="a.comentario">{{ a.comentario }}</p>
          </li>
        </ul>
      </section>
    </template>
  </div>
</template>

<style scoped>
.media strong {
  font-size: 2rem;
}
.barra {
  display: grid;
  grid-template-columns: 3rem 1fr 3rem;
  align-items: center;
  gap: 0.5rem;
}
.trilho {
  height: 0.6rem;
  background: var(--cor-fundo-suave);
  border-radius: 99px;
  overflow: hidden;
}
.cheio {
  display: block;
  height: 100%;
  background: var(--cor-primaria);
}
.avaliacoes li {
  padding: 0.5rem 0;
  border-bottom: 1px solid var(--cor-borda, #ddd);
}
.avaliacoes p {
  margin: 0.25rem 0 0;
}
</style>
