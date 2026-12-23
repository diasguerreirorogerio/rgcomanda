<script setup lang="ts">
/**
 * Painel da cozinha: Recebido → Em preparo → Pronto, com filtro por setor,
 * alerta de tempo, som em pedido novo, tela cheia, reconexão automática e
 * impressão do pedido (80 mm).
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { gravar, ler } from '@/shared/armazenamento'
import { useAuth } from '@/shared/auth'
import AreaInterna from '@/shared/components/AreaInterna.vue'
import { formatarHora, quandoAbre } from '@/shared/formato'
import { useTelaAcesa } from '@/shared/telaAcesa'
import { useTempoReal, type AvisoEquipe } from '@/shared/tempoReal'
import PausaPedidos from './PausaPedidos.vue'
import {
  alertaDoPedido,
  aPreparar,
  AVANCO,
  bipe,
  COLUNAS,
  esperaHora,
  formatarQtd,
  minutosDesde,
  naFilaDesde,
  NOME_SETOR,
  ordenarFila,
  textoTempo,
  VOLTA,
  type PedidoPainel,
  type RespostaPainel,
} from './painel'

const auth = useAuth()
useTelaAcesa()
const CHAVE_SETOR = 'rgc:painel:setor'
const CHAVE_IMPRESSAO = 'rgc:painel:impressao-auto'

const pedidos = ref<PedidoPainel[]>([])
const amarelo = ref(10)
const vermelho = ref(20)
const setores = ref<string[]>(['cozinha', 'chapa', 'bar', 'balcao'])
const setor = ref<string>(ler(CHAVE_SETOR) ?? '')
const carregando = ref(true)
const erro = ref<string | null>(null)
const agora = ref(Date.now())
const ocupado = ref<Set<string>>(new Set())
const novos = ref<Set<string>>(new Set())
const imprimindo = ref<PedidoPainel | null>(null)
const telaCheia = ref(false)
let audio: AudioContext | null = null
const somAtivo = ref(false)
/** Imprime sozinho cada pedido novo. Fica gravado neste aparelho: ligue em um só. */
const impressaoAuto = ref(ler(CHAVE_IMPRESSAO) === '1')
const CHAVE_RESUMO = 'rgc:painel:a-preparar'
const verResumo = ref(ler(CHAVE_RESUMO) === '1')
const resumo = computed(() => aPreparar(naFila.value))
const CHAVE_LETRA = 'rgc:painel:letra-grande'
const letraGrande = ref(ler(CHAVE_LETRA) === '1')
/** Itens já feitos, riscados só neste aparelho. */
const CHAVE_FEITOS = 'rgc:painel:feitos'
const feitos = ref<string[]>((ler(CHAVE_FEITOS) ?? '').split(',').filter(Boolean))
/** Repete o som enquanto houver pedido que ninguém começou. */
const CHAVE_INSISTIR = 'rgc:painel:insistir'
const insistir = ref(ler(CHAVE_INSISTIR) === '1')
const pausadaAte = ref<string | null>(null)
const filaImpressao: PedidoPainel[] = []
const vistos = new Set<string>()

const podeEntregar = computed(() => auth.usuario?.perfil !== 'cozinha')

const agendados = computed(() =>
  pedidos.value
    .filter((p) => esperaHora(p, agora.value))
    .sort((a, b) => a.entrega!.preparar_em!.localeCompare(b.entrega!.preparar_em!)),
)
const naFila = computed(() => ordenarFila(pedidos.value.filter((p) => !esperaHora(p, agora.value))))
const porColuna = computed(() =>
  Object.fromEntries(COLUNAS.map((c) => [c.status, naFila.value.filter((p) => p.status === c.status)])),
)

/** Chegou a hora de um agendado: destaca, toca e imprime como um pedido novo. */
watch(
  () => new Set(agendados.value.map((p) => p.id)),
  (agoraEsperam, antes) => {
    for (const p of naFila.value) {
      if (!antes.has(p.id) || agoraEsperam.has(p.id) || p.status !== 'recebido') continue
      destacar(p)
      if (somAtivo.value && audio) bipe(audio)
      void imprimirFila()
    }
  },
)

function destacar(p: PedidoPainel): void {
  novos.value.add(p.id)
  setTimeout(() => novos.value.delete(p.id), 8000)
  if (impressaoAuto.value) filaImpressao.push(p)
}

async function carregar(): Promise<void> {
  try {
    const q = setor.value ? `?setor=${encodeURIComponent(setor.value)}` : ''
    const r = await api<RespostaPainel>(`/painel/pedidos${q}`)
    const primeira = vistos.size === 0 && carregando.value
    for (const p of r.pedidos) {
      const novo = !vistos.has(p.id) && !primeira && p.status === 'recebido'
      if (novo && !esperaHora(p, Date.now())) destacar(p)
      vistos.add(p.id)
    }
    pedidos.value = r.pedidos
    amarelo.value = r.alerta_amarelo_min
    vermelho.value = r.alerta_vermelho_min
    setores.value = r.setores
    termicas.value = r.impressoras ?? 0
    pausadaAte.value = r.pausada_ate ?? null
    erro.value = null
    void imprimirFila()
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar os pedidos.'
  } finally {
    carregando.value = false
  }
}

// Vários avisos juntos viram uma recarga só.
let recarga: ReturnType<typeof setTimeout> | null = null
function recarregarEmBreve(): void {
  if (recarga) return
  recarga = setTimeout(() => {
    recarga = null
    void carregar()
  }, 150)
}

function aoAviso(a: AvisoEquipe): void {
  if (a.tipo === 'pedido.criado' && a.status === 'recebido' && somAtivo.value && audio) bipe(audio)
  if (a.tipo.startsWith('pedido.') || a.tipo === 'loja.pausa') recarregarEmBreve()
}

const { estado } = useTempoReal({ aoAviso, aoConectar: recarregarEmBreve })

async function mudar(p: PedidoPainel, status: string): Promise<void> {
  if (ocupado.value.has(p.id)) return
  ocupado.value.add(p.id)
  const anterior = p.status
  p.status = status as PedidoPainel['status'] // resposta imediata na tela
  try {
    const q = setor.value ? `?setor=${encodeURIComponent(setor.value)}` : ''
    const r = await api<PedidoPainel>(`/painel/pedidos/${p.id}${q}`, {
      method: 'PATCH',
      json: { status },
    })
    if (status === 'entregue') pedidos.value = pedidos.value.filter((x) => x.id !== p.id)
    else Object.assign(p, r)
  } catch (e) {
    p.status = anterior
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível atualizar o pedido.'
    void carregar()
  } finally {
    ocupado.value.delete(p.id)
  }
}

function escolherSetor(s: string): void {
  setor.value = s
  gravar(CHAVE_SETOR, s)
  carregando.value = true
  void carregar()
}

async function ativarSom(): Promise<void> {
  if (somAtivo.value) {
    somAtivo.value = false
    return
  }
  const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
  if (!Ctx) return
  audio ??= new Ctx()
  await audio.resume()
  somAtivo.value = true
  bipe(audio)
}

async function alternarTelaCheia(): Promise<void> {
  try {
    if (document.fullscreenElement) await document.exitFullscreen()
    else await document.documentElement.requestFullscreen()
  } catch {
    // navegador sem suporte (ex.: iPhone)
  }
}

function aoMudarTelaCheia(): void {
  telaCheia.value = !!document.fullscreenElement
}

function alternarImpressao(): void {
  impressaoAuto.value = !impressaoAuto.value
  gravar(CHAVE_IMPRESSAO, impressaoAuto.value ? '1' : '')
}

function alternarResumo(): void {
  verResumo.value = !verResumo.value
  gravar(CHAVE_RESUMO, verResumo.value ? '1' : '')
}

function alternarLetra(): void {
  letraGrande.value = !letraGrande.value
  gravar(CHAVE_LETRA, letraGrande.value ? '1' : '')
}

function alternarInsistir(): void {
  insistir.value = !insistir.value
  gravar(CHAVE_INSISTIR, insistir.value ? '1' : '')
}

function riscar(id: string): void {
  feitos.value = feitos.value.includes(id)
    ? feitos.value.filter((x) => x !== id)
    : [...feitos.value, id].slice(-300) // os antigos saem sozinhos
  gravar(CHAVE_FEITOS, feitos.value.join(','))
}

let imprimindoFila = false
const termicas = ref(0)
const reimpresso = ref<string | null>(null)
async function reimprimirTermica(p: PedidoPainel): Promise<void> {
  try {
    await api(`/painel/pedidos/${p.id}/reimprimir`, { method: 'POST' })
    reimpresso.value = p.id
    setTimeout(() => (reimpresso.value = null), 3000)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível reimprimir.'
  }
}

async function imprimirFila(): Promise<void> {
  if (imprimindoFila) return
  imprimindoFila = true
  try {
    for (let p = filaImpressao.shift(); p; p = filaImpressao.shift()) await imprimir(p)
  } finally {
    imprimindoFila = false
  }
}

async function imprimir(p: PedidoPainel): Promise<void> {
  imprimindo.value = p
  await nextTick()
  window.print()
  imprimindo.value = null
}

function alerta(p: PedidoPainel) {
  return alertaDoPedido(p, agora.value, amarelo.value, vermelho.value)
}

const ROTULO_ALERTA = { normal: '', atencao: 'Atenção', atrasado: 'Atrasado' } as const

let relogio: ReturnType<typeof setInterval> | null = null
let cobranca: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  void carregar()
  relogio = setInterval(() => (agora.value = Date.now()), 15_000)
  cobranca = setInterval(() => {
    if (insistir.value && somAtivo.value && audio && porColuna.value.recebido?.length) bipe(audio)
  }, 30_000)
  document.addEventListener('fullscreenchange', aoMudarTelaCheia)
})
onBeforeUnmount(() => {
  if (relogio) clearInterval(relogio)
  if (cobranca) clearInterval(cobranca)
  if (recarga) clearTimeout(recarga)
  document.removeEventListener('fullscreenchange', aoMudarTelaCheia)
  void audio?.close()
})
</script>

<template>
  <AreaInterna titulo="Cozinha" largo>
    <div class="painel">
      <div class="barra">
        <div class="setores" role="group" aria-label="Setor de preparo">
          <button type="button" :aria-pressed="setor === ''" :class="{ ativo: setor === '' }" @click="escolherSetor('')">
            Todos
          </button>
          <button
            v-for="s in setores"
            :key="s"
            type="button"
            :aria-pressed="setor === s"
            :class="{ ativo: setor === s }"
            @click="escolherSetor(s)"
          >
            {{ NOME_SETOR[s] ?? s }}
          </button>
        </div>
        <div class="controles">
          <span class="conexao" :class="estado" role="status">
            <span aria-hidden="true">●</span>
            {{ estado === 'conectado' ? 'Ao vivo' : estado === 'conectando' ? 'Conectando…' : 'Sem conexão, tentando de novo' }}
          </span>
          <button type="button" :aria-pressed="somAtivo" @click="ativarSom">
            {{ somAtivo ? '🔔 Som ligado' : '🔕 Ativar som' }}
          </button>
          <button
            v-if="somAtivo"
            type="button"
            class="insistir"
            :aria-pressed="insistir"
            title="Toca de novo a cada 30 segundos enquanto houver pedido em Recebido."
            @click="alternarInsistir"
          >
            {{ insistir ? '🔁 Repetindo o som' : '🔁 Repetir até iniciar' }}
          </button>
          <button
            type="button"
            :aria-pressed="impressaoAuto"
            title="Imprime sozinho cada pedido novo. Ligue em um aparelho só."
            @click="alternarImpressao"
          >
            {{ impressaoAuto ? '🖨 Impressão automática' : '🖨 Imprimir sozinho' }}
          </button>
          <button type="button" class="ver-resumo" :aria-pressed="verResumo" @click="alternarResumo">
            {{ verResumo ? '📋 Esconder “a preparar”' : '📋 A preparar' }}
          </button>
          <button type="button" :aria-pressed="letraGrande" @click="alternarLetra">
            {{ letraGrande ? 'Letra normal' : 'Letra maior' }}
          </button>
          <PausaPedidos :ate="pausadaAte" @mudou="pausadaAte = $event" />
          <button type="button" @click="alternarTelaCheia">
            {{ telaCheia ? 'Sair da tela cheia' : 'Tela cheia' }}
          </button>
          <RouterLink :to="{ name: 'esgotados' }" class="botao-link">🚫 Esgotados</RouterLink>
          <RouterLink :to="{ name: 'etiquetas' }" class="botao-link">🏷 Etiquetas</RouterLink>
        </div>
      </div>
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

      <section v-if="verResumo" class="resumo" aria-labelledby="t-resumo">
        <h2 id="t-resumo">A preparar (todos os pedidos)</h2>
        <p v-if="!resumo.length" class="vazio">Nada a preparar.</p>
        <ul v-else>
          <li v-for="l in resumo" :key="l.chave">
            <strong>{{ formatarQtd({ quantidade: l.quantidade.toFixed(3), unidade: l.unidade }) }} {{ l.nome }}</strong>
            <span v-if="l.adicionais.length" class="adicionais">{{ l.adicionais.join(' · ') }}</span>
            <span v-if="l.observacao" class="obs">⚠ {{ l.observacao }}</span>
          </li>
        </ul>
      </section>

      <section v-if="agendados.length" class="resumo agendados" aria-labelledby="t-agendados">
        <h2 id="t-agendados">🕒 Agendados <span class="contagem">{{ agendados.length }}</span></h2>
        <ul>
          <li v-for="p in agendados" :key="p.id">
            <strong>#{{ String(p.numero).padStart(3, '0') }} · {{ quandoAbre(p.entrega!.agendado_para!) }}</strong>
            <span>
              {{ p.itens.map((i) => `${formatarQtd(i)} ${i.nome}`).join(', ') }}
            </span>
            <span class="quando">Entra na fila {{ quandoAbre(p.entrega!.preparar_em!) }}</span>
            <button type="button" :disabled="ocupado.has(p.id)" @click="mudar(p, 'em_preparo')">
              Começar agora
            </button>
          </li>
        </ul>
      </section>

      <div class="colunas" :class="{ grande: letraGrande }">
        <section v-for="c in COLUNAS" :key="c.status" class="coluna" :aria-labelledby="`col-${c.status}`">
          <h2 :id="`col-${c.status}`">
            {{ c.titulo }} <span class="contagem">{{ porColuna[c.status]?.length ?? 0 }}</span>
          </h2>
          <p v-if="carregando" class="vazio">Carregando…</p>
          <p v-else-if="!porColuna[c.status]?.length" class="vazio">Nenhum pedido.</p>
          <article
            v-for="p in porColuna[c.status]"
            :key="p.id"
            class="cartao"
            :class="[alerta(p), { novo: novos.has(p.id), urgente: p.urgente && p.status !== 'pronto' }]"
          >
            <header>
              <strong class="ponto">{{ p.ponto.identificador }}</strong>
              <span class="numero">#{{ String(p.numero).padStart(3, '0') }}</span>
            </header>
            <p class="tempo">
              <span>{{ formatarHora(p.criado_em) }} · {{ textoTempo(minutosDesde(naFilaDesde(p), agora)) }}</span>
              <strong v-if="alerta(p) !== 'normal'" class="selo">⏱ {{ ROTULO_ALERTA[alerta(p)] }}</strong>
            </p>
            <p v-if="p.urgente && p.status !== 'pronto'" class="faixa-urgente">🔥 URGENTE</p>
            <p v-if="p.entrega" class="cliente">
              {{ p.entrega.modalidade === 'entrega' ? '🛵 Entrega' : '🛍 Retirada' }}
              <template v-if="p.entrega.bairro"> · {{ p.entrega.bairro }}</template>
              <strong v-if="p.entrega.agendado_para"> · 🕒 {{ quandoAbre(p.entrega.agendado_para) }}</strong>
            </p>
            <p v-if="p.nome_cliente" class="cliente">{{ p.nome_cliente }}</p>
            <ul class="itens">
              <li v-for="i in p.itens" :key="i.id">
                <button
                  type="button"
                  class="item"
                  :class="{ feito: feitos.includes(i.id) }"
                  :aria-pressed="feitos.includes(i.id)"
                  title="Toque para riscar o que já está feito"
                  @click="riscar(i.id)"
                >
                  <span class="qtd">{{ feitos.includes(i.id) ? '✓' : formatarQtd(i) }}</span>
                  <span>
                    <strong>{{ i.nome }}</strong>
                    <span v-if="!setor && p.setores.length > 1" class="setor">{{ NOME_SETOR[i.setor_preparo] }}</span>
                    <span v-if="i.adicionais.length" class="adicionais">{{ i.adicionais.join(' · ') }}</span>
                    <span v-if="i.observacao" class="obs">⚠ {{ i.observacao }}</span>
                  </span>
                </button>
              </li>
            </ul>
            <p v-if="p.observacao" class="obs pedido">⚠ {{ p.observacao }}</p>
            <footer>
              <button
                v-if="AVANCO[p.status]"
                type="button"
                class="primario avancar"
                :disabled="ocupado.has(p.id)"
                @click="mudar(p, AVANCO[p.status].para)"
              >
                {{ AVANCO[p.status].rotulo }}
              </button>
              <button
                v-else-if="p.status === 'pronto' && podeEntregar"
                type="button"
                class="primario avancar"
                :disabled="ocupado.has(p.id)"
                @click="mudar(p, 'entregue')"
              >
                Entregue
              </button>
              <button
                v-if="VOLTA[p.status]"
                type="button"
                :disabled="ocupado.has(p.id)"
                :aria-label="`Voltar pedido ${p.numero}`"
                @click="mudar(p, VOLTA[p.status])"
              >
                ↩
              </button>
              <button
                v-if="termicas"
                type="button"
                :aria-label="`Reimprimir pedido ${p.numero} na impressora térmica`"
                @click="reimprimirTermica(p)"
              >
                {{ reimpresso === p.id ? '✓' : '🖨' }}
              </button>
              <button
                v-else
                type="button"
                :aria-label="`Imprimir pedido ${p.numero}`"
                @click="imprimir(p)"
              >
                🖨
              </button>
            </footer>
          </article>
        </section>
      </div>
    </div>

    <Teleport to="body">
      <div v-if="imprimindo" class="impressao">
        <p class="i-grande">{{ imprimindo.ponto.identificador }}</p>
        <p>Pedido #{{ String(imprimindo.numero).padStart(3, '0') }} · {{ formatarHora(imprimindo.criado_em) }}</p>
        <p v-if="imprimindo.entrega" class="i-grande">
          {{ imprimindo.entrega.modalidade === 'entrega' ? 'ENTREGA' : 'RETIRADA' }}
          <template v-if="imprimindo.entrega.agendado_para">{{ quandoAbre(imprimindo.entrega.agendado_para) }}</template>
        </p>
        <p v-if="imprimindo.nome_cliente">{{ imprimindo.nome_cliente }}</p>
        <hr />
        <div v-for="i in imprimindo.itens" :key="i.id" class="i-item">
          <p><strong>{{ formatarQtd(i) }} {{ i.nome }}</strong></p>
          <p v-for="a in i.adicionais" :key="a">+ {{ a }}</p>
          <p v-if="i.observacao">OBS: {{ i.observacao }}</p>
        </div>
        <p v-if="imprimindo.observacao"><strong>OBS: {{ imprimindo.observacao }}</strong></p>
        <hr />
        <p class="i-rodape">Não é documento fiscal</p>
      </div>
    </Teleport>
  </AreaInterna>
</template>

<style scoped>
.cartao.urgente {
  outline: 3px solid var(--cor-erro);
}
.faixa-urgente {
  margin: 0.25rem 0;
  padding: 0.125rem 0.5rem;
  border-radius: 4px;
  background: var(--cor-erro);
  color: #fff;
  font-weight: 700;
}
.painel {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.barra {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 0.5rem;
}
.setores,
.controles {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
}
.ativo {
  background: var(--cor-primaria);
  border-color: var(--cor-primaria);
  color: #fff;
  font-weight: 600;
}
.conexao {
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
}
.conexao.conectado span {
  color: var(--cor-sucesso);
}
.conexao.conectando span {
  color: var(--cor-aviso);
}
.conexao.desconectado {
  color: var(--cor-erro);
  font-weight: 600;
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
  margin: 0;
}
.resumo {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.75rem;
}
.resumo h2 {
  font-size: 1.125rem;
  margin: 0 0 0.5rem;
}
.resumo ul {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 0.5rem;
  list-style: none;
  margin: 0;
  padding: 0;
  font-size: 1.125rem;
}
.resumo li {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
}
.colunas {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0.75rem;
  align-items: start;
}
@media (max-width: 800px) {
  .colunas {
    grid-template-columns: 1fr;
  }
}
.coluna {
  background: var(--cor-fundo);
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.5rem;
  min-height: 50vh;
}
.coluna h2 {
  font-size: 1.125rem;
  margin: 0.25rem 0.25rem 0.5rem;
  display: flex;
  justify-content: space-between;
}
.contagem {
  background: var(--cor-fundo-suave);
  border-radius: 999px;
  padding: 0 0.6rem;
  font-size: 0.9375rem;
}
.vazio {
  color: var(--cor-texto-suave);
  text-align: center;
}
.cartao {
  background: var(--cor-fundo);
  border: 1px solid var(--cor-borda);
  border-left: 8px solid var(--cor-borda-campo);
  border-radius: var(--raio);
  padding: 0.75rem;
  margin-bottom: 0.5rem;
}
.cartao.atencao {
  border-left-color: var(--cor-aviso-borda);
  background: var(--cor-aviso-fundo);
}
.cartao.atrasado {
  border-left-color: var(--cor-erro);
  background: var(--cor-erro-fundo);
}
.cartao.novo {
  animation: piscar 1s ease-in-out 3;
}
@keyframes piscar {
  50% {
    box-shadow: 0 0 0 4px var(--cor-primaria);
  }
}
@media (prefers-reduced-motion: reduce) {
  .cartao.novo {
    animation: none;
    box-shadow: 0 0 0 3px var(--cor-primaria);
  }
}
.cartao header {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}
.ponto {
  font-size: 1.375rem;
}
.numero {
  font-weight: 700;
  font-size: 1.125rem;
}
.tempo {
  display: flex;
  justify-content: space-between;
  margin: 0.125rem 0 0.25rem;
  color: var(--cor-texto-suave);
}
.selo {
  color: var(--cor-erro);
}
.atencao .selo {
  color: var(--cor-aviso);
}
.cliente {
  margin: 0;
  font-weight: 600;
}
.itens {
  list-style: none;
  padding: 0;
  margin: 0.5rem 0;
  font-size: 1.125rem;
}
.colunas.grande .cartao {
  zoom: 1.3;
}
.itens li {
  border-top: 1px dashed var(--cor-borda);
}
.item {
  display: flex;
  gap: 0.5rem;
  width: 100%;
  min-height: 44px;
  padding: 0.25rem 0;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  text-align: left;
}
.item.feito strong {
  text-decoration: line-through;
}
.item.feito {
  opacity: 0.65;
}
.item > span:last-child {
  display: flex;
  flex-direction: column;
}
.qtd {
  font-weight: 800;
  min-width: 2.5ch;
}
.setor,
.adicionais {
  font-size: 0.9375rem;
  color: var(--cor-texto-suave);
}
.obs {
  font-weight: 700;
  color: var(--cor-aviso);
  background: var(--cor-aviso-fundo);
  border-radius: 6px;
  padding: 0.125rem 0.375rem;
  margin-top: 0.125rem;
}
.quando {
  color: var(--cor-texto-suave);
}
.obs.pedido {
  margin: 0 0 0.5rem;
}
.cartao footer {
  display: flex;
  gap: 0.5rem;
}
.avancar {
  flex: 1;
  min-height: 52px;
  font-size: 1.0625rem;
}
</style>

<style>
/* Impressão do pedido em 80 mm: só o conteúdo de .impressao. */
.impressao {
  display: none;
}
@media print {
  @page {
    size: 80mm auto;
    margin: 3mm;
  }
  body > *:not(.impressao) {
    display: none !important;
  }
  .impressao {
    display: block;
    width: 74mm;
    font-family: ui-monospace, 'Courier New', monospace;
    font-size: 12pt;
    color: #000;
  }
  .impressao p {
    margin: 0 0 1mm;
  }
  .impressao .i-grande {
    font-size: 18pt;
    font-weight: 700;
  }
  .impressao .i-item {
    margin-bottom: 2mm;
  }
  .impressao .i-rodape {
    text-align: center;
    font-size: 9pt;
  }
}
</style>
