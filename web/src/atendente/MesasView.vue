<script setup lang="ts">
/** Mapa de mesas: situação, valor e o que pede ação. Toque abre a conta ou lança pedido. */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { gravar, ler } from '@/shared/armazenamento'
import { formatarHora, formatarReais } from '@/shared/formato'
import { textoTempo } from '@/painel/painel'
import {
  ICONE_SITUACAO,
  ROTULO_SITUACAO,
  ordenarMesas,
  mesasPara,
  semPedirHa,
  useSalao,
  valorEmAberto,
  type Mesa,
} from './salao'

const salao = useSalao()
const agora = ref(Date.now())
let relogio: ReturnType<typeof setInterval> | undefined
onMounted(() => (relogio = setInterval(() => (agora.value = Date.now()), 30_000)))
onBeforeUnmount(() => clearInterval(relogio))
const filtro = ref<'todas' | 'ocupadas' | 'livres'>('todas')

const CHAVE_AMBIENTE = 'rgc:atendente:ambiente'
const ambientes = computed(() =>
  [...new Set(salao.mesas.filter((m) => m.tipo === 'mesa' && m.ambiente).map((m) => m.ambiente!))].sort(
    (a, b) => a.localeCompare(b, 'pt-BR'),
  ),
)
/** Fica gravado no aparelho: cada garçom vê a sua parte da casa. */
const escolhido = ref(ler(CHAVE_AMBIENTE) ?? '')
const ambiente = computed(() => (ambientes.value.includes(escolhido.value) ? escolhido.value : ''))
function escolherAmbiente(a: string): void {
  escolhido.value = a
  gravar(CHAVE_AMBIENTE, a)
}

/** Só faz sentido perguntar se a loja informou os lugares das mesas. */
const temLugares = computed(() => salao.mesas.some((m) => m.lugares))
const pessoas = ref<number | ''>('')

const mesas = computed(() => {
  const lista = ordenarMesas(
    salao.mesas.filter((m) => m.tipo === 'mesa' && (!ambiente.value || m.ambiente === ambiente.value)),
  )
  if (filtro.value === 'ocupadas') return lista.filter((m) => m.sessoes.length > 0)
  if (filtro.value === 'livres')
    return pessoas.value ? mesasPara(lista, pessoas.value) : lista.filter((m) => !m.sessoes.length)
  return lista
})
const outros = computed(() => salao.mesas.filter((m) => m.tipo !== 'mesa'))
const ocupadas = computed(() => salao.mesas.filter((m) => m.tipo === 'mesa' && m.sessoes.length > 0).length)

function destino(m: Mesa) {
  const s = m.sessoes[0]
  return s
    ? { name: 'atendente-sessao', params: { id: s.id } }
    : { name: 'atendente-lancar', params: { pontoId: m.id } }
}

function detalhe(m: Mesa): string {
  const s = m.sessoes[0]
  if (!s) return m.lugares ? `${m.lugares} ${m.lugares === 1 ? 'lugar' : 'lugares'}` : 'Toque para lançar'
  const partes = [formatarReais(valorEmAberto(m))]
  if (s.pessoas) partes.push(`${s.pessoas} ${s.pessoas === 1 ? 'pessoa' : 'pessoas'}`)
  return partes.join(' · ')
}
</script>

<template>
  <section aria-labelledby="t-mesas">
    <div class="cabeca">
      <h2 id="t-mesas">Mesas <small>{{ ocupadas }} {{ ocupadas === 1 ? "ocupada" : "ocupadas" }}</small></h2>
      <div class="filtros" role="group" aria-label="Filtrar mesas">
        <button
          v-for="f in (['todas', 'ocupadas', 'livres'] as const)"
          :key="f"
          type="button"
          :aria-pressed="filtro === f"
          @click="filtro = f"
        >
          {{ f === 'todas' ? 'Todas' : f === 'ocupadas' ? 'Ocupadas' : 'Livres' }}
        </button>
      </div>
    </div>
    <div v-if="ambientes.length" class="filtros ambientes" role="group" aria-label="Ambiente">
      <button type="button" :aria-pressed="!ambiente" @click="escolherAmbiente('')">Casa toda</button>
      <button
        v-for="a in ambientes"
        :key="a"
        type="button"
        :aria-pressed="ambiente === a"
        @click="escolherAmbiente(a)"
      >
        {{ a }}
      </button>
    </div>
    <label v-if="filtro === 'livres' && temLugares" class="pessoas">
      Para quantas pessoas?
      <input v-model.number="pessoas" type="number" min="1" max="99" inputmode="numeric" name="pessoas" />
    </label>
    <p v-if="salao.carregado && !mesas.length" class="vazio">Nenhuma mesa aqui.</p>
    <ul class="grade">
      <li v-for="m in mesas" :key="m.id">
        <RouterLink :to="destino(m)" class="mesa" :class="m.situacao" :data-teste="m.identificador">
          <strong>{{ m.identificador }}</strong>
          <span class="situacao">
            <span aria-hidden="true">{{ ICONE_SITUACAO[m.situacao] }}</span>
            {{ ROTULO_SITUACAO[m.situacao] }}
          </span>
          <span class="valor">{{ detalhe(m) }}</span>
          <span v-if="m.sessoes[0]?.aguardando" class="marca alerta">
            {{ m.sessoes[0].aguardando }} a confirmar
          </span>
          <span v-if="m.sessoes[0]?.prontos" class="marca">
            {{ m.sessoes[0].prontos }} pronto{{ m.sessoes[0].prontos > 1 ? 's' : '' }}
          </span>
          <span v-if="m.sessoes[0]?.parada" class="marca">Parada há horas</span>
          <span v-if="semPedirHa(m.sessoes[0], agora) !== null" class="marca">
            ⏳ Sem pedir há {{ textoTempo(semPedirHa(m.sessoes[0], agora)!) }}
          </span>
          <span v-if="m.sessoes[0]?.nota_interna" class="marca">📌 {{ m.sessoes[0].nota_interna }}</span>
          <span v-if="m.sessoes[0]?.garcom" class="marca">👤 {{ m.sessoes[0].garcom.nome }}</span>
          <span v-if="m.reserva" class="marca">
            📅 {{ m.reserva.nome }} · {{ formatarHora(m.reserva.inicio) }} · {{ m.reserva.pessoas }}p
          </span>
        </RouterLink>
      </li>
    </ul>
  </section>

  <section v-for="p in outros" :key="p.id" :aria-label="p.identificador" class="balcao">
    <div class="cabeca">
      <h2>{{ p.identificador }} <small>{{ p.sessoes.length }} em aberto</small></h2>
      <RouterLink
        v-if="p.tipo !== 'online'"
        class="botao primario"
        :to="{ name: 'atendente-lancar', params: { pontoId: p.id } }"
      >
        + Novo pedido
      </RouterLink>
    </div>
    <ul class="lista">
      <li v-for="s in p.sessoes" :key="s.id">
        <RouterLink :to="{ name: 'atendente-sessao', params: { id: s.id } }" class="linha">
          <span>
            <template v-if="s.entrega">{{ s.entrega.modalidade === 'entrega' ? '🛵' : '🛍' }}</template>
            {{ s.nome_cliente || 'Sem nome' }}
          </span>
          <span>{{ formatarReais(s.total) }}</span>
          <span v-if="s.aguardando" class="marca alerta">a confirmar</span>
          <span v-else-if="s.prontos" class="marca">pronto</span>
        </RouterLink>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.pessoas {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin: 0.5rem 0;
}
.pessoas input {
  width: 5rem;
  min-height: 44px;
}
.cabeca {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 0.5rem;
}
h2 {
  font-size: 1.125rem;
  margin: 0.5rem 0;
}
h2 small {
  font-weight: 400;
  color: var(--cor-texto-suave);
  font-size: 0.875rem;
}
.filtros {
  display: flex;
  gap: 0.25rem;
}
.filtros button[aria-pressed='true'] {
  background: var(--cor-primaria);
  color: #fff;
  border-color: var(--cor-primaria);
}
.vazio {
  color: var(--cor-texto-suave);
}
.grade {
  list-style: none;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(9.5rem, 1fr));
  gap: 0.5rem;
}
.mesa {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  min-height: 6.5rem;
  padding: 0.75rem;
  border: 1px solid var(--cor-borda);
  border-top: 6px solid var(--cor-borda-campo);
  border-radius: var(--raio);
  color: var(--cor-texto);
  text-decoration: none;
  background: var(--cor-fundo);
}
.mesa strong {
  font-size: 1.0625rem;
}
.mesa.ocupada {
  border-top-color: var(--cor-primaria);
}
.mesa.reservada {
  border-top-color: var(--cor-aviso-borda);
  background: var(--cor-aviso-fundo);
}
.mesa.conta {
  border-top-color: var(--cor-sucesso);
  background: var(--cor-sucesso-fundo);
}
.mesa.chamado {
  border-top-color: var(--cor-erro);
  background: var(--cor-erro-fundo);
}
.situacao {
  font-size: 0.875rem;
  font-weight: 600;
}
.valor {
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
}
.marca {
  align-self: flex-start;
  font-size: 0.75rem;
  font-weight: 700;
  border-radius: 999px;
  padding: 0.0625rem 0.5rem;
  background: var(--cor-fundo-suave);
}
.marca.alerta {
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
}
.balcao {
  margin-top: 1rem;
}
.botao {
  display: inline-flex;
  align-items: center;
  min-height: var(--toque-min);
  padding: 0 1rem;
  border-radius: var(--raio);
  text-decoration: none;
}
.botao.primario {
  background: var(--cor-primaria);
  color: #fff;
  font-weight: 600;
}
.lista {
  list-style: none;
  padding: 0;
}
.linha {
  display: flex;
  gap: 0.75rem;
  align-items: center;
  min-height: var(--toque-min);
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  margin-bottom: 0.375rem;
  color: var(--cor-texto);
  text-decoration: none;
}
.linha span:first-child {
  flex: 1;
}
</style>
