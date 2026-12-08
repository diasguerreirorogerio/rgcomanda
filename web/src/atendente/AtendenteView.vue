<script setup lang="ts">
/**
 * Atendente (PWA). Nesta fase: chamados (garçom e conta) e pedidos prontos
 * para entregar, ao vivo. Mesas, lançar pedido e confirmar entram na Fase 6.
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import AreaInterna from '@/shared/components/AreaInterna.vue'
import { useTempoReal, type AvisoEquipe } from '@/shared/tempoReal'
import { bipe, minutosDesde, textoTempo, type PedidoPainel, type RespostaPainel } from '@/painel/painel'

interface Chamado {
  id: string
  tipo: 'garcom' | 'conta'
  ponto: { tipo: string; identificador: string }
  criado_em: string
}

const ROTULO = { garcom: 'Chamou o garçom', conta: 'Pediu a conta' } as const

const chamados = ref<Chamado[]>([])
const prontos = ref<PedidoPainel[]>([])
const erro = ref<string | null>(null)
const agora = ref(Date.now())
const ocupado = ref<Set<string>>(new Set())
const somAtivo = ref(false)
let audio: AudioContext | null = null

async function carregar(): Promise<void> {
  try {
    const [c, p] = await Promise.all([
      api<Chamado[]>('/atendente/chamados'),
      api<RespostaPainel>('/painel/pedidos'),
    ])
    chamados.value = c
    prontos.value = p.pedidos.filter((x) => x.status === 'pronto')
    erro.value = null
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar.'
  }
}

let recarga: ReturnType<typeof setTimeout> | null = null
function recarregarEmBreve(): void {
  recarga ??= setTimeout(() => {
    recarga = null
    void carregar()
  }, 150)
}

function aoAviso(a: AvisoEquipe): void {
  const chama = a.tipo === 'chamado.criado' || (a.tipo === 'pedido.atualizado' && a.status === 'pronto')
  if (chama) {
    if (somAtivo.value && audio) bipe(audio)
    navigator.vibrate?.(200)
  }
  if (a.tipo.startsWith('chamado.') || a.tipo.startsWith('pedido.')) recarregarEmBreve()
}

const { estado } = useTempoReal({ aoAviso, aoConectar: recarregarEmBreve })

async function acao(id: string, fazer: () => Promise<unknown>): Promise<void> {
  if (ocupado.value.has(id)) return
  ocupado.value.add(id)
  try {
    await fazer()
    await carregar()
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível concluir.'
  } finally {
    ocupado.value.delete(id)
  }
}

const atender = (c: Chamado) =>
  acao(c.id, () => api(`/atendente/chamados/${c.id}`, { method: 'PATCH', json: { status: 'atendido' } }))
const entregar = (p: PedidoPainel) =>
  acao(p.id, () => api(`/painel/pedidos/${p.id}`, { method: 'PATCH', json: { status: 'entregue' } }))

async function ativarSom(): Promise<void> {
  const Ctx = window.AudioContext
  if (!Ctx) return
  audio ??= new Ctx()
  await audio.resume()
  somAtivo.value = !somAtivo.value
  if (somAtivo.value) bipe(audio)
}

let relogio: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  void carregar()
  relogio = setInterval(() => (agora.value = Date.now()), 15_000)
})
onBeforeUnmount(() => {
  if (relogio) clearInterval(relogio)
  if (recarga) clearTimeout(recarga)
  void audio?.close()
})
</script>

<template>
  <AreaInterna titulo="Atendente">
    <div class="topo">
      <span class="conexao" :class="estado" role="status">
        <span aria-hidden="true">●</span>
        {{ estado === 'conectado' ? 'Ao vivo' : estado === 'conectando' ? 'Conectando…' : 'Sem conexão' }}
      </span>
      <button type="button" :aria-pressed="somAtivo" @click="ativarSom">
        {{ somAtivo ? '🔔 Som ligado' : '🔕 Ativar som' }}
      </button>
    </div>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

    <section aria-labelledby="t-chamados">
      <h2 id="t-chamados">Chamados <span class="contagem">{{ chamados.length }}</span></h2>
      <p v-if="!chamados.length" class="vazio">Nenhum chamado aberto.</p>
      <ul class="lista">
        <li v-for="c in chamados" :key="c.id" class="linha" :class="c.tipo">
          <div>
            <strong>{{ c.ponto.identificador }}</strong>
            <span>{{ c.tipo === 'conta' ? '🧾' : '🙋' }} {{ ROTULO[c.tipo] }}</span>
            <small>há {{ textoTempo(minutosDesde(c.criado_em, agora)) }}</small>
          </div>
          <button type="button" class="primario" :disabled="ocupado.has(c.id)" @click="atender(c)">
            Atendido
          </button>
        </li>
      </ul>
    </section>

    <section aria-labelledby="t-prontos">
      <h2 id="t-prontos">Prontos para entregar <span class="contagem">{{ prontos.length }}</span></h2>
      <p v-if="!prontos.length" class="vazio">Nada pronto no momento.</p>
      <ul class="lista">
        <li v-for="p in prontos" :key="p.id" class="linha">
          <div>
            <strong>{{ p.ponto.identificador }} · #{{ String(p.numero).padStart(3, '0') }}</strong>
            <span>{{ p.itens.map((i) => `${Number(i.quantidade) || i.quantidade}× ${i.nome}`).join(', ') }}</span>
            <small v-if="p.pronto_em">pronto há {{ textoTempo(minutosDesde(p.pronto_em, agora)) }}</small>
          </div>
          <button type="button" class="primario" :disabled="ocupado.has(p.id)" @click="entregar(p)">
            Entregue
          </button>
        </li>
      </ul>
    </section>
  </AreaInterna>
</template>

<style scoped>
.topo {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.conexao {
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
}
.conexao.conectado span {
  color: #15803d;
}
.conexao.desconectado {
  color: #b91c1c;
  font-weight: 600;
}
.erro {
  color: #b91c1c;
  font-weight: 600;
}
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
  border-left: 6px solid #a8a29e;
  border-radius: var(--raio);
  margin-bottom: 0.5rem;
}
.linha.garcom {
  border-left-color: #2563eb;
}
.linha.conta {
  border-left-color: #15803d;
}
.linha div {
  display: flex;
  flex-direction: column;
  gap: 0.125rem;
}
.linha small {
  color: var(--cor-texto-suave);
}
</style>
