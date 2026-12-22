<script setup lang="ts">
/** Como está o dia: vendas, meta e o que precisa de atenção agora. */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarHora, formatarReais } from '@/shared/formato'
import { mensagem } from './gestao/util'

interface Hoje {
  vendas: string
  pedidos: number
  ticket_pedido: string
  recebido: string
  semana_passada: { vendas: string; pedidos: number; variacao_pct: number | null }
  meta: string
  meta_pct: number | null
  contas_abertas: number
  valor_em_aberto: string
  na_cozinha: number
  atrasados: number
  chamados: number
  esgotados: number
  estoque_baixo: number
  pausada_ate: string | null
}

const h = ref<Hoje | null>(null)
const erro = ref('')

async function carregar(): Promise<void> {
  try {
    h.value = await api<Hoje>('/admin/hoje')
    erro.value = ''
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function comparacao(s: Hoje['semana_passada']): string {
  if (s.variacao_pct === null) return 'Sem vendas nesta hora na semana passada'
  const v = s.variacao_pct
  const sinal = v > 0 ? `▲ ${v}% acima` : v < 0 ? `▼ ${-v}% abaixo` : 'Igual ao valor'
  return `${sinal} da semana passada, até esta hora (${formatarReais(s.vendas)})`
}

let relogio: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  void carregar()
  relogio = setInterval(() => {
    if (!document.hidden) void carregar()
  }, 60_000)
})
onBeforeUnmount(() => {
  if (relogio) clearInterval(relogio)
})
</script>

<template>
  <section aria-labelledby="t-hoje">
    <h2 id="t-hoje">Hoje</h2>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <template v-if="h">
      <div class="numeros">
        <div class="numero">
          <small>Vendas</small>
          <strong>{{ formatarReais(h.vendas) }}</strong>
          <small>{{ comparacao(h.semana_passada) }}</small>
        </div>
        <div class="numero">
          <small>Pedidos</small>
          <strong>{{ h.pedidos }}</strong>
          <small>média de {{ formatarReais(h.ticket_pedido) }}</small>
        </div>
        <div class="numero">
          <small>Recebido</small>
          <strong>{{ formatarReais(h.recebido) }}</strong>
          <small>
            {{ formatarReais(h.valor_em_aberto) }} em {{ h.contas_abertas }}
            {{ h.contas_abertas === 1 ? 'conta aberta' : 'contas abertas' }}
          </small>
        </div>
      </div>
      <div v-if="h.meta_pct !== null" class="meta">
        <label for="meta-dia">
          Meta do dia: {{ h.meta_pct }}% de {{ formatarReais(h.meta) }}
          <template v-if="h.meta_pct >= 100"> 🎉</template>
        </label>
        <progress id="meta-dia" max="100" :value="Math.min(100, h.meta_pct)" />
      </div>
      <ul class="atencao" aria-label="Precisa de atenção">
        <li v-if="h.pausada_ate" class="alerta">
          <RouterLink :to="{ name: 'esgotados' }">
            ⏸ Pedidos do cliente pausados até {{ formatarHora(h.pausada_ate) }}
          </RouterLink>
        </li>
        <li :class="{ alerta: h.atrasados }">
          <RouterLink :to="{ name: 'painel' }">
            {{ h.na_cozinha }} na cozinha<template v-if="h.atrasados">, {{ h.atrasados }} com atraso</template>
          </RouterLink>
        </li>
        <li v-if="h.chamados" class="alerta">
          <RouterLink :to="{ name: 'atendente-avisos' }">
            {{ h.chamados }} {{ h.chamados === 1 ? 'chamado aberto' : 'chamados abertos' }}
          </RouterLink>
        </li>
        <li v-if="h.esgotados">
          <RouterLink :to="{ name: 'esgotados' }">
            {{ h.esgotados }} {{ h.esgotados === 1 ? 'produto esgotado' : 'produtos esgotados' }}
          </RouterLink>
        </li>
        <li v-if="h.estoque_baixo" class="alerta">
          <RouterLink :to="{ name: 'admin-estoque' }">
            {{ h.estoque_baixo }} {{ h.estoque_baixo === 1 ? 'insumo acabando' : 'insumos acabando' }}
          </RouterLink>
        </li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.numeros {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 0.75rem;
}
.numero {
  display: grid;
  align-content: start;
  gap: 0.25rem;
  padding: 0.75rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
}
.numero strong {
  font-size: 1.5rem;
}
.numero small {
  color: var(--cor-texto-suave);
}
.meta {
  display: grid;
  gap: 0.25rem;
  margin-top: 0.75rem;
}
progress {
  width: 100%;
  height: 0.75rem;
  accent-color: var(--cor-primaria);
}
.atencao {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  list-style: none;
  margin: 0.75rem 0 1.5rem;
  padding: 0;
}
.atencao a {
  display: flex;
  align-items: center;
  min-height: var(--toque-min);
  padding: 0 0.75rem;
  border: 1px solid var(--cor-borda);
  border-radius: 999px;
}
.atencao .alerta a {
  background: var(--cor-aviso-fundo);
  border-color: var(--cor-aviso-borda);
  color: var(--cor-aviso);
  font-weight: 600;
}
.erro {
  color: var(--cor-erro);
}
</style>
