<script setup lang="ts">
/** Avisos do salão: pedidos pelo QR a confirmar, chamados e pedidos prontos. */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { haQuanto, minutosDesde } from '@/painel/painel'
import { formatarReais } from '@/shared/formato'
import MotivoDialogo from './MotivoDialogo.vue'
import { mensagemDeErro, numeroPedido, useSalao, type Chamado, type PedidoSalao } from './salao'

const salao = useSalao()
const ROTULO = { garcom: 'Chamou o garçom', conta: 'Pediu a conta' } as const
const agora = ref(Date.now())
const ocupado = ref<Set<string>>(new Set())
const erro = ref<string | null>(null)
const recusando = ref<PedidoSalao | null>(null)

async function acao(id: string, fazer: () => Promise<unknown>): Promise<boolean> {
  if (ocupado.value.has(id)) return false
  ocupado.value.add(id)
  erro.value = null
  try {
    await fazer()
    await salao.carregar()
    return true
  } catch (e) {
    erro.value = mensagemDeErro(e)
    await salao.carregar()
    return false
  } finally {
    ocupado.value.delete(id)
  }
}

const confirmar = (p: PedidoSalao) =>
  acao(p.id, () => api(`/atendente/pedidos/${p.id}/confirmar`, { method: 'POST' }))
async function recusar(motivo: string): Promise<void> {
  const p = recusando.value
  if (!p) return
  if (await acao(p.id, () => api(`/atendente/pedidos/${p.id}/cancelar`, { method: 'POST', json: { motivo } })))
    recusando.value = null
}
const atender = (c: Chamado) =>
  acao(c.id, () => api(`/atendente/chamados/${c.id}`, { method: 'PATCH', json: { status: 'atendido' } }))
const entregar = (p: PedidoSalao) =>
  acao(p.id, () => api(`/painel/pedidos/${p.id}`, { method: 'PATCH', json: { status: 'entregue' } }))

const resumo = (p: PedidoSalao) =>
  p.itens.map((i) => `${i.unidade === 'kg' ? `${i.quantidade} kg` : `${Number(i.quantidade)}×`} ${i.nome}`).join(', ')

let relogio: ReturnType<typeof setInterval> | null = null
onMounted(() => (relogio = setInterval(() => (agora.value = Date.now()), 15_000)))
onBeforeUnmount(() => relogio && clearInterval(relogio))
</script>

<template>
  <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

  <section aria-labelledby="t-confirmar">
    <h2 id="t-confirmar">A confirmar <span class="contagem">{{ salao.aguardando.length }}</span></h2>
    <p v-if="!salao.aguardando.length" class="vazio">Nenhum pedido aguardando.</p>
    <ul class="lista">
      <li v-for="p in salao.aguardando" :key="p.id" class="linha aguardando">
        <div>
          <strong>{{ p.ponto.identificador }} · #{{ numeroPedido(p.numero) }}</strong>
          <span>{{ resumo(p) }}</span>
          <small>{{ formatarReais(p.total) }} · {{ haQuanto(minutosDesde(p.criado_em, agora)) }}</small>
        </div>
        <div class="botoes">
          <button type="button" :disabled="ocupado.has(p.id)" @click="recusando = p">Recusar</button>
          <button type="button" class="primario" :disabled="ocupado.has(p.id)" @click="confirmar(p)">
            Confirmar
          </button>
        </div>
      </li>
    </ul>
  </section>

  <section aria-labelledby="t-chamados">
    <h2 id="t-chamados">Chamados <span class="contagem">{{ salao.chamados.length }}</span></h2>
    <p v-if="!salao.chamados.length" class="vazio">Nenhum chamado aberto.</p>
    <ul class="lista">
      <li v-for="c in salao.chamados" :key="c.id" class="linha" :class="c.tipo">
        <div>
          <RouterLink :to="{ name: 'atendente-sessao', params: { id: c.sessao_id } }">
            <strong>{{ c.ponto.identificador }}</strong>
          </RouterLink>
          <span>{{ c.tipo === 'conta' ? '🧾' : '🙋' }} {{ ROTULO[c.tipo] }}</span>
          <small>{{ haQuanto(minutosDesde(c.criado_em, agora)) }}</small>
        </div>
        <button type="button" class="primario" :disabled="ocupado.has(c.id)" @click="atender(c)">
          Atendido
        </button>
      </li>
    </ul>
  </section>

  <section aria-labelledby="t-prontos">
    <h2 id="t-prontos">Prontos para entregar <span class="contagem">{{ salao.prontos.length }}</span></h2>
    <p v-if="!salao.prontos.length" class="vazio">Nada pronto no momento.</p>
    <ul class="lista">
      <li v-for="p in salao.prontos" :key="p.id" class="linha pronto">
        <div>
          <strong>{{ p.ponto.identificador }} · #{{ numeroPedido(p.numero) }}</strong>
          <span>{{ resumo(p) }}</span>
          <small v-if="p.pronto_em">pronto {{ haQuanto(minutosDesde(p.pronto_em, agora)) }}</small>
        </div>
        <button type="button" class="primario" :disabled="ocupado.has(p.id)" @click="entregar(p)">
          Entregue
        </button>
      </li>
    </ul>
  </section>

  <MotivoDialogo
    v-if="recusando"
    :titulo="`Recusar pedido #${numeroPedido(recusando.numero)}`"
    texto="O pedido some da conta e a cozinha não recebe."
    acao="Recusar pedido"
    :ocupado="ocupado.has(recusando.id)"
    @cancelar="recusando = null"
    @confirmar="recusar"
  />
</template>

<style scoped>
h2 {
  font-size: 1.125rem;
  display: flex;
  gap: 0.5rem;
  align-items: center;
}
.contagem {
  background: var(--cor-fundo-suave);
  border-radius: 999px;
  padding: 0 0.6rem;
  font-size: 0.9375rem;
}
.vazio {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.lista {
  list-style: none;
  padding: 0;
}
.linha {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.75rem;
  padding: 0.75rem;
  border: 1px solid var(--cor-borda);
  border-left: 6px solid var(--cor-borda-campo);
  border-radius: var(--raio);
  margin-bottom: 0.5rem;
}
.linha.aguardando {
  border-left-color: var(--cor-aviso-borda);
}
.linha.garcom {
  border-left-color: var(--cor-primaria);
}
.linha.conta,
.linha.pronto {
  border-left-color: var(--cor-sucesso);
}
.linha > div:first-child {
  display: flex;
  flex-direction: column;
  gap: 0.125rem;
}
.linha small {
  color: var(--cor-texto-suave);
}
.botoes {
  display: flex;
  gap: 0.375rem;
  flex-shrink: 0;
}
</style>
