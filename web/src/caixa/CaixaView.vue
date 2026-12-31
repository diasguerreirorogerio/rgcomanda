<script setup lang="ts">
/**
 * Caixa (PC): turno no topo, contas abertas à esquerda e a conta escolhida à
 * direita. Atualiza ao vivo pelo WebSocket da loja.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { useAuth } from '@/shared/auth'
import AreaInterna from '@/shared/components/AreaInterna.vue'
import { formatarHora, formatarReais } from '@/shared/formato'
import { useTempoReal } from '@/shared/tempoReal'
import ContaCaixa from './ContaCaixa.vue'
import ContasFechadas from './ContasFechadas.vue'
import EntregasCaixa from './EntregasCaixa.vue'
import FiadoCaixa from './FiadoCaixa.vue'
import OutrosCaixas from './OutrosCaixas.vue'
import TurnoCaixa from './TurnoCaixa.vue'
import type { Conta, ContaResumo, Turno } from './caixa'

const auth = useAuth()
const nomeLoja = computed(() => auth.usuario?.loja?.nome ?? '')

const turno = ref<Turno | null>(null)
const abertos = ref<Turno[]>([])
const outros = computed(() => abertos.value.filter((t) => t.id !== turno.value?.id))
const podeFecharOutros = computed(() => ['gerente', 'dono'].includes(auth.usuario?.perfil ?? ''))
const contas = ref<ContaResumo[]>([])
const selecionada = ref<Conta | null>(null)
const fechadaAgora = ref<Conta | null>(null)
const busca = ref('')
const erro = ref<string | null>(null)
const carregado = ref(false)

const filtradas = computed(() => {
  const t = busca.value.trim().toLowerCase()
  if (!t) return contas.value
  return contas.value.filter((c) =>
    `${c.ponto.identificador} ${c.nome_cliente ?? ''}`.toLowerCase().includes(t),
  )
})
const totalAberto = computed(() => contas.value.reduce((s, c) => s + Number(c.pendente), 0))

async function carregar(): Promise<void> {
  try {
    const [t, c, a] = await Promise.all([
      api<Turno | null>('/caixa/turnos/atual'),
      api<ContaResumo[]>('/caixa/sessoes'),
      api<Turno[]>('/caixa/turnos/abertos'),
    ])
    turno.value = t
    abertos.value = a
    contas.value = c
    erro.value = null
    carregado.value = true
    if (selecionada.value) await abrir(selecionada.value.id, false)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar.'
  }
}

async function abrir(id: string, limpar = true): Promise<void> {
  if (limpar) fechadaAgora.value = null
  try {
    selecionada.value = await api<Conta>(`/caixa/sessoes/${id}`)
  } catch (e) {
    if (e instanceof ErroApi && e.status === 404) selecionada.value = null
  }
}

function atualizada(c: Conta): void {
  selecionada.value = c
  void carregar()
}

function fechada(c: Conta): void {
  fechadaAgora.value = c
  selecionada.value = null
  void carregar()
}

let recarga: ReturnType<typeof setTimeout> | null = null
function recarregarEmBreve(): void {
  recarga ??= setTimeout(() => {
    recarga = null
    void carregar()
  }, 200)
}
const { estado } = useTempoReal({
  aoAviso: (a) => {
    if (a.tipo.startsWith('pedido.') || a.tipo.startsWith('sessao.') || a.tipo.startsWith('chamado.') || a.tipo.startsWith('turno.') || a.tipo.startsWith('pagamento.'))
      recarregarEmBreve()
  },
  aoConectar: recarregarEmBreve,
})

onMounted(carregar)
onBeforeUnmount(() => recarga && clearTimeout(recarga))
</script>

<template>
  <AreaInterna titulo="Caixa">
    <TurnoCaixa :turno="turno" :nome-loja="nomeLoja" @mudou="turno = $event; carregar()" />
    <OutrosCaixas :turnos="outros" :pode-fechar="podeFecharOutros" @mudou="carregar" />
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <EntregasCaixa />
    <FiadoCaixa :turno-aberto="!!turno" @recebido="carregar" />

    <div class="caixa">
      <aside aria-labelledby="t-contas">
        <div class="cabeca">
          <h2 id="t-contas">Contas abertas</h2>
          <span class="conexao" :class="estado" role="status">
            <span aria-hidden="true">●</span> {{ estado === 'conectado' ? 'Ao vivo' : estado === 'conectando' ? 'Conectando…' : 'Sem conexão' }}
          </span>
        </div>
        <p class="sub">{{ contas.length }} em aberto · {{ formatarReais(totalAberto.toFixed(2)) }} a receber</p>
        <input v-model="busca" type="search" placeholder="Buscar mesa ou nome" aria-label="Buscar conta" />
        <p v-if="carregado && !filtradas.length" class="vazio">Nenhuma conta aberta.</p>
        <ul class="lista">
          <li v-for="c in filtradas" :key="c.id">
            <button
              type="button"
              class="item"
              :class="{ ativa: selecionada?.id === c.id, pedida: c.status === 'conta_solicitada' }"
              :aria-current="selecionada?.id === c.id"
              @click="abrir(c.id)"
            >
              <span class="nome">
                <strong>{{ c.ponto.identificador }}</strong>
                <small v-if="c.status === 'conta_solicitada'">🧾 Conta pedida</small>
                <small v-else-if="c.parada">⏸ Parada</small>
                <small v-if="c.nome_cliente">{{ c.nome_cliente }}</small>
              </span>
              <span class="valores">
                <strong>{{ formatarReais(c.pendente) }}</strong>
                <small>desde {{ formatarHora(c.aberta_em) }}</small>
              </span>
            </button>
          </li>
        </ul>
        <ContasFechadas @abrir="abrir" />
      </aside>

      <section class="detalhe" aria-label="Conta escolhida">
        <ContaCaixa
          v-if="selecionada"
          :conta="selecionada"
          :turno-aberto="!!turno"
          :nome-loja="nomeLoja"
          @atualizada="atualizada"
          @fechada="fechada"
        />
        <div v-else-if="fechadaAgora" class="ok" role="status">
          <p>✓ {{ fechadaAgora.ponto.identificador }} fechada: {{ formatarReais(fechadaAgora.total) }}.</p>
          <p v-if="fechadaAgora.ponto.tipo === 'mesa'">A mesa está livre.</p>
        </div>
        <p v-else class="vazio">Escolha uma conta à esquerda.</p>
      </section>
    </div>
  </AreaInterna>
</template>

<style scoped>
.caixa {
  display: grid;
  grid-template-columns: minmax(15rem, 20rem) minmax(0, 1fr);
  gap: 1.5rem;
}
/* lista de contas e conta escolhida em cartões, como no RG Connect */
.caixa > aside,
.caixa > .detalhe {
  background: var(--cor-fundo);
  border: 1px solid var(--cor-borda);
  border-radius: 10px;
  padding: 16px;
  align-self: start;
}
@media (max-width: 800px) {
  .caixa {
    grid-template-columns: 1fr;
  }
}
.cabeca {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
h2 {
  font-size: 1.125rem;
  margin: 0;
}
.sub {
  margin: 0.25rem 0 0.5rem;
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
}
aside input {
  width: 100%;
  min-height: var(--toque-min);
  padding: 0 0.5rem;
}
.conexao {
  font-size: 0.8125rem;
  color: var(--cor-texto-suave);
}
.conexao.conectado span {
  color: var(--cor-sucesso);
}
.conexao.desconectado {
  color: var(--cor-erro);
  font-weight: 600;
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.vazio {
  color: var(--cor-texto-suave);
}
.lista {
  list-style: none;
  padding: 0;
  margin: 0.5rem 0 0;
}
.item {
  width: 100%;
  display: flex;
  justify-content: space-between;
  gap: 0.5rem;
  text-align: left;
  padding: 0.5rem 0.75rem;
  margin-bottom: 0.375rem;
  border-left: 5px solid var(--cor-primaria);
}
.item.pedida {
  border-left-color: var(--cor-sucesso);
  background: var(--cor-sucesso-fundo);
}
.item.ativa {
  outline: 2px solid var(--cor-primaria);
}
.nome,
.valores {
  display: flex;
  flex-direction: column;
}
.valores {
  align-items: flex-end;
}
small {
  color: var(--cor-texto-suave);
  font-size: 0.8125rem;
}
.ok {
  background: var(--cor-sucesso-fundo);
  padding: 1rem;
  border-radius: var(--raio);
  font-weight: 600;
}
.ok p {
  margin: 0.25rem 0;
}
</style>
