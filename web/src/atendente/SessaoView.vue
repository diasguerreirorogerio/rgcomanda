<script setup lang="ts">
/**
 * Conta de uma mesa (ou pedido de balcão): pedidos e itens com status, e as
 * ações do salão: confirmar, recusar, cancelar item, entregar, chamados,
 * pessoas/nome, transferir e juntar mesas.
 */
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '@/shared/api'
import { useAuth } from '@/shared/auth'
import { textoChamado } from '@/shared/chamado'
import { formatarHora, formatarReais } from '@/shared/formato'
import type { ItemPedido, Pedido } from '@/cliente/tipos'
import MotivoDialogo from './MotivoDialogo.vue'
import MoverItens from './MoverItens.vue'
import EntregaInfo from '@/shared/EntregaInfo.vue'
import {
  ROTULO_STATUS_PEDIDO,
  mensagemDeErro,
  numeroPedido,
  useSalao,
  type SessaoDetalhe,
} from './salao'

const props = defineProps<{ id: string }>()
const salao = useSalao()
const router = useRouter()
const auth = useAuth()
const garcons = ref<{ id: string; nome: string }[]>([])
const passaMesa = computed(() => auth.usuario?.perfil !== 'atendente')
const gerente = computed(() => ['gerente', 'dono'].includes(auth.usuario?.perfil ?? ''))
const presenteando = ref<ItemPedido | null>(null)
const minha = computed(() => sessao.value?.garcom?.id === auth.usuario?.id)

const sessao = ref<SessaoDetalhe | null>(null)
const naoEncontrada = ref(false)
const erro = ref<string | null>(null)
const ocupado = ref(false)
const cancelando = ref<{ tipo: 'item'; item: ItemPedido } | { tipo: 'pedido'; pedido: Pedido } | null>(
  null,
)
const painel = ref<'transferir' | 'juntar' | 'mover' | 'dados' | 'rodizio' | null>(null)
const juntarSel = ref<string[]>([])
const pessoas = ref<number | null>(null)
const nome = ref('')
const nota = ref('')
interface RodizioOpcao {
  id: string
  nome: string
  preco_adulto: string
  preco_crianca: string | null
}
const rodizios = ref<RodizioOpcao[]>([])
const rodizioSel = ref('')
const adultos = ref(1)
const criancas = ref(0)
const rodizioEscolhido = computed(() => rodizios.value.find((r) => r.id === rodizioSel.value))

const ativa = computed(() => ['aberta', 'conta_solicitada'].includes(sessao.value?.status ?? ''))
const pendente = computed(() =>
  sessao.value ? Math.max(0, Number(sessao.value.total) - Number(sessao.value.total_pago)) : 0,
)
const chamadosAbertos = computed(() => salao.chamados.filter((c) => c.sessao_id === props.id))

/** Destinos para transferir: mesas livres e balcões (não o ponto atual). */
const destinosTransferir = computed(() =>
  salao.mesas.filter(
    (m) => m.id !== sessao.value?.ponto.id && (m.tipo !== 'mesa' || !m.sessoes.length),
  ),
)
/** Contas que podem vir para esta: outras sessões abertas. */
const contasParaJuntar = computed(() =>
  salao.mesas.flatMap((m) =>
    m.sessoes
      .filter((s) => s.id !== props.id)
      .map((s) => ({ ...s, identificador: m.identificador })),
  ),
)

async function carregar(): Promise<void> {
  try {
    sessao.value = await api<SessaoDetalhe>(`/atendente/sessoes/${props.id}`)
    naoEncontrada.value = false
  } catch (e) {
    if ((e as { status?: number }).status === 404) naoEncontrada.value = true
    else erro.value = mensagemDeErro(e, 'Não foi possível carregar a conta.')
  }
}

watch(() => props.id, carregar, { immediate: true })
// Qualquer aviso do tempo real recarrega a conta aberta na tela.
watch(() => salao.versao, () => void carregar())

async function fazer(fn: () => Promise<SessaoDetalhe | unknown>): Promise<boolean> {
  if (ocupado.value) return false
  ocupado.value = true
  erro.value = null
  try {
    const r = await fn()
    if (r && typeof r === 'object' && 'pedidos' in r) sessao.value = r as SessaoDetalhe
    else await carregar()
    void salao.carregar()
    return true
  } catch (e) {
    erro.value = mensagemDeErro(e)
    await carregar()
    return false
  } finally {
    ocupado.value = false
  }
}

const post = (url: string, json?: unknown) =>
  api<SessaoDetalhe>(url, { method: 'POST', ...(json !== undefined ? { json } : {}) })

const confirmar = (p: Pedido) => fazer(() => post(`/atendente/pedidos/${p.id}/confirmar`))
const entregar = (p: Pedido) =>
  fazer(() => api(`/painel/pedidos/${p.id}`, { method: 'PATCH', json: { status: 'entregue' } }))
const atenderChamado = (id: string) =>
  fazer(() => api(`/atendente/chamados/${id}`, { method: 'PATCH', json: { status: 'atendido' } }))

async function cancelar(motivo: string): Promise<void> {
  const c = cancelando.value
  if (!c) return
  const url =
    c.tipo === 'item' ? `/atendente/itens/${c.item.id}/cancelar` : `/atendente/pedidos/${c.pedido.id}/cancelar`
  if (await fazer(() => post(url, { motivo }))) cancelando.value = null
}

async function darCortesia(motivo: string): Promise<void> {
  const i = presenteando.value
  if (i && (await fazer(() => post(`/atendente/itens/${i.id}/cortesia`, { motivo }))))
    presenteando.value = null
}
const desfazerCortesia = (i: ItemPedido) =>
  fazer(() => api<SessaoDetalhe>(`/atendente/itens/${i.id}/cortesia`, { method: 'DELETE' }))

async function definirGarcom(usuarioId: string | null): Promise<void> {
  await fazer(() =>
    api<SessaoDetalhe>(`/atendente/sessoes/${props.id}/garcom`, {
      method: 'PUT',
      json: { usuario_id: usuarioId },
    }),
  )
}

async function carregarGarcons(): Promise<void> {
  if (!passaMesa.value || garcons.value.length) return
  try {
    garcons.value = await api<{ id: string; nome: string }[]>('/atendente/garcons')
  } catch {
    garcons.value = []
  }
}

function abrirDados(): void {
  pessoas.value = sessao.value?.pessoas ?? null
  nome.value = sessao.value?.nome_cliente ?? ''
  nota.value = sessao.value?.nota_interna ?? ''
  painel.value = painel.value === 'dados' ? null : 'dados'
}

async function salvarDados(): Promise<void> {
  const ok = await fazer(() =>
    api<SessaoDetalhe>(`/atendente/sessoes/${props.id}`, {
      method: 'PATCH',
      json: { pessoas: pessoas.value || null, nome_cliente: nome.value, nota_interna: nota.value },
    }),
  )
  if (ok) painel.value = null
}

async function abrirRodizio(): Promise<void> {
  if (painel.value === 'rodizio') {
    painel.value = null
    return
  }
  try {
    rodizios.value = await api<RodizioOpcao[]>('/atendente/rodizios')
  } catch {
    rodizios.value = []
  }
  const atual = sessao.value?.rodizio
  rodizioSel.value = atual?.id ?? rodizios.value[0]?.id ?? ''
  adultos.value = atual?.adultos ?? sessao.value?.pessoas ?? 1
  criancas.value = atual?.criancas ?? 0
  painel.value = 'rodizio'
}

async function salvarRodizio(tirar = false): Promise<void> {
  const json = tirar
    ? { rodizio_id: null }
    : { rodizio_id: rodizioSel.value, adultos: adultos.value || 0, criancas: criancas.value || 0 }
  const ok = await fazer(async () => {
    await api(`/atendente/sessoes/${props.id}/rodizio`, { method: 'PUT', json })
    return null
  })
  if (ok) painel.value = null
}

async function transferir(pontoId: string): Promise<void> {
  if (await fazer(() => post(`/atendente/sessoes/${props.id}/transferir`, { ponto_id: pontoId })))
    painel.value = null
}

async function moverItens(
  pontoId: string,
  itens: string[],
  quantidades: Record<string, string>,
): Promise<void> {
  const json = { ponto_id: pontoId, itens, quantidades }
  if (await fazer(() => post(`/atendente/sessoes/${props.id}/mover-itens`, json)))
    painel.value = null
}

async function juntar(): Promise<void> {
  if (!juntarSel.value.length) return
  const ok = await fazer(() =>
    post('/atendente/sessoes/juntar', { destino_id: props.id, origens: juntarSel.value }),
  )
  if (ok) {
    painel.value = null
    juntarSel.value = []
  }
}

function lancar(): void {
  if (!sessao.value) return
  void router.push({
    name: 'atendente-lancar',
    params: { pontoId: sessao.value.ponto.id },
    query: { sessao: props.id },
  })
}

function alternarUrgente(p: Pedido): void {
  void fazer(() =>
    api(`/atendente/pedidos/${p.id}/urgente`, { method: 'PUT', json: { urgente: !p.urgente } }),
  )
}

const qtd = (i: ItemPedido) => (i.unidade === 'kg' ? `${i.quantidade} kg` : `${Number(i.quantidade)}×`)
</script>

<template>
  <p><RouterLink :to="{ name: 'atendente' }">← Mesas</RouterLink></p>
  <p v-if="naoEncontrada" class="vazio">Esta conta não existe mais.</p>
  <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

  <template v-if="sessao">
    <header class="topo">
      <div>
        <h2>{{ sessao.ponto.identificador }}</h2>
        <p class="sub">
          <template v-if="sessao.status === 'conta_solicitada'">🧾 Conta pedida · </template>
          <template v-else-if="!ativa">Encerrada · </template>
          Aberta às {{ formatarHora(sessao.aberta_em) }}
          <template v-if="sessao.pessoas"> · {{ sessao.pessoas }} pessoas</template>
          <template v-if="sessao.nome_cliente"> · {{ sessao.nome_cliente }}</template>
        </p>
        <p v-if="sessao.nota_interna" class="nota-interna">📌 {{ sessao.nota_interna }}</p>
        <p v-if="sessao.ponto.tipo === 'mesa' || sessao.garcom" class="garcom">
          👤 {{ sessao.garcom ? `Garçom: ${sessao.garcom.nome}` : 'Sem garçom' }}
          <template v-if="ativa">
            <button v-if="!minha" type="button" :disabled="ocupado" @click="definirGarcom(auth.usuario!.id)">
              Assumir mesa
            </button>
            <button v-else type="button" :disabled="ocupado" @click="definirGarcom(null)">Soltar</button>
            <select
              v-if="passaMesa"
              :value="sessao.garcom?.id ?? ''"
              aria-label="Passar a mesa para"
              @focus="carregarGarcons"
              @change="definirGarcom(($event.target as HTMLSelectElement).value || null)"
            >
              <option value="">Passar para…</option>
              <option v-if="sessao.garcom" :value="sessao.garcom.id">{{ sessao.garcom.nome }}</option>
              <template v-for="g in garcons" :key="g.id">
                <option v-if="g.id !== sessao.garcom?.id" :value="g.id">{{ g.nome }}</option>
              </template>
            </select>
          </template>
        </p>
        <EntregaInfo v-if="sessao.entrega" :entrega="sessao.entrega" />
      </div>
      <button v-if="ativa" type="button" class="primario" @click="lancar">+ Lançar pedido</button>
    </header>

    <ul v-if="chamadosAbertos.length" class="chamados">
      <li v-for="c in chamadosAbertos" :key="c.id">
        <span>{{ c.tipo === 'conta' ? '🧾' : '🙋' }} {{ textoChamado(c) }}</span>
        <button type="button" :disabled="ocupado" @click="atenderChamado(c.id)">Atendido</button>
      </li>
    </ul>

    <p v-if="!sessao.pedidos.length" class="vazio">Nenhum pedido ainda.</p>
    <article
      v-for="p in sessao.pedidos"
      :key="p.id"
      class="pedido"
      :class="p.status"
      :aria-label="`Pedido ${numeroPedido(p.numero)}`"
    >
      <header>
        <strong>#{{ numeroPedido(p.numero) }}<template v-if="p.nome_cliente"> · {{ p.nome_cliente }}</template></strong>
        <strong v-if="p.urgente" class="urgente">🔥 Urgente</strong>
        <span class="status">{{ ROTULO_STATUS_PEDIDO[p.status] ?? p.status }}</span>
        <small>{{ formatarHora(p.criado_em) }} · {{ p.origem === 'qr' ? 'QR' : 'Atendente' }}</small>
      </header>
      <ul class="itens">
        <li v-for="i in p.itens" :key="i.id" :class="{ cancelado: i.status === 'cancelado' }">
          <div>
            <span>{{ qtd(i) }} {{ i.nome }}</span>
            <small v-if="i.adicionais.length">{{ i.adicionais.map((a) => a.nome).join(', ') }}</small>
            <small v-if="i.observacao" class="obs">“{{ i.observacao }}”</small>
            <small v-if="i.status === 'cancelado'" class="motivo">
              Cancelado<template v-if="i.motivo_cancelamento">: {{ i.motivo_cancelamento }}</template>
            </small>
          </div>
          <span class="preco">{{ i.cortesia ? '🎁 Cortesia' : formatarReais(i.total) }}</span>
          <button
            v-if="gerente && ativa && i.status !== 'cancelado' && (i.cortesia || Number(i.total) > 0)"
            type="button"
            class="cortesia"
            :aria-label="i.cortesia ? `Voltar a cobrar ${i.nome}` : `Dar ${i.nome} de cortesia`"
            :disabled="ocupado"
            @click="i.cortesia ? desfazerCortesia(i) : (presenteando = i)"
          >
            {{ i.cortesia ? 'Cobrar' : 'Cortesia' }}
          </button>
          <button
            v-if="ativa && i.status !== 'cancelado'"
            type="button"
            class="mini"
            :aria-label="`Cancelar ${i.nome}`"
            :disabled="ocupado"
            @click="cancelando = { tipo: 'item', item: i }"
          >
            ✕
          </button>
        </li>
      </ul>
      <p v-if="p.observacao" class="obs">Obs.: {{ p.observacao }}</p>
      <footer v-if="ativa && p.status !== 'cancelado'">
        <span>{{ formatarReais(p.total) }}</span>
        <button
          v-if="['recebido', 'em_preparo'].includes(p.status)"
          type="button"
          :aria-pressed="!!p.urgente"
          :disabled="ocupado"
          @click="alternarUrgente(p)"
        >
          {{ p.urgente ? 'Tirar urgência' : '🔥 Urgente' }}
        </button>
        <template v-if="p.status === 'aguardando_confirmacao'">
          <button type="button" :disabled="ocupado" @click="cancelando = { tipo: 'pedido', pedido: p }">
            Recusar
          </button>
          <button type="button" class="primario" :disabled="ocupado" @click="confirmar(p)">Confirmar</button>
        </template>
        <button
          v-else-if="['recebido', 'em_preparo', 'pronto'].includes(p.status)"
          type="button"
          :class="{ primario: p.status === 'pronto' }"
          :disabled="ocupado"
          @click="entregar(p)"
        >
          Entregue
        </button>
      </footer>
    </article>

    <dl class="totais">
      <dt>Subtotal</dt>
      <dd>{{ formatarReais(sessao.subtotal) }}</dd>
      <template v-if="sessao.rodizio">
        <dt>Rodízio {{ sessao.rodizio.nome }}</dt>
        <dd>{{ formatarReais(sessao.rodizio.valor) }}</dd>
      </template>
      <template v-if="Number(sessao.couvert)">
        <dt>Couvert</dt>
        <dd>{{ formatarReais(sessao.couvert!) }}</dd>
      </template>
      <template v-if="Number(sessao.consumacao_complemento)">
        <dt>Consumação mínima</dt>
        <dd>{{ formatarReais(sessao.consumacao_complemento!) }}</dd>
      </template>
      <template v-if="Number(sessao.taxa_servico)">
        <dt>Taxa de serviço</dt>
        <dd>{{ formatarReais(sessao.taxa_servico) }}</dd>
      </template>
      <template v-if="Number(sessao.taxa_entrega)">
        <dt>Taxa de entrega</dt>
        <dd>{{ formatarReais(sessao.taxa_entrega!) }}</dd>
      </template>
      <template v-if="Number(sessao.desconto)">
        <dt>Desconto</dt>
        <dd>− {{ formatarReais(sessao.desconto) }}</dd>
      </template>
      <dt class="total">Total</dt>
      <dd class="total">{{ formatarReais(sessao.total) }}</dd>
      <template v-if="Number(sessao.total_pago)">
        <dt>Pago</dt>
        <dd>{{ formatarReais(sessao.total_pago) }}</dd>
        <dt>Falta</dt>
        <dd>{{ formatarReais(pendente) }}</dd>
      </template>
    </dl>

    <div v-if="ativa" class="acoes">
      <button type="button" :aria-expanded="painel === 'dados'" @click="abrirDados">Pessoas, nome e recado</button>
      <button
        v-if="sessao.ponto.tipo === 'mesa'"
        type="button"
        :aria-expanded="painel === 'rodizio'"
        @click="abrirRodizio"
      >
        Rodízio
      </button>
      <button
        type="button"
        :aria-expanded="painel === 'transferir'"
        @click="painel = painel === 'transferir' ? null : 'transferir'"
      >
        Transferir
      </button>
      <button
        type="button"
        :aria-expanded="painel === 'juntar'"
        @click="painel = painel === 'juntar' ? null : 'juntar'"
      >
        Juntar mesas
      </button>
      <button
        v-if="!sessao.entrega"
        type="button"
        :aria-expanded="painel === 'mover'"
        @click="painel = painel === 'mover' ? null : 'mover'"
      >
        Passar itens
      </button>
    </div>

    <form v-if="painel === 'dados'" class="painel" @submit.prevent="salvarDados">
      <label>Pessoas <input v-model.number="pessoas" type="number" min="1" max="99" inputmode="numeric" /></label>
      <label>Nome <input v-model="nome" maxlength="60" autocomplete="off" /></label>
      <label>
        Recado para a equipe (o cliente não vê)
        <input v-model="nota" name="nota-interna" maxlength="200" autocomplete="off" />
      </label>
      <button type="submit" class="primario" :disabled="ocupado">Salvar</button>
    </form>

    <form v-if="painel === 'rodizio'" class="painel" @submit.prevent="salvarRodizio()">
      <p v-if="!rodizios.length" class="vazio">Nenhum rodízio cadastrado (Admin › Gestão).</p>
      <template v-else>
        <label>
          Rodízio
          <select v-model="rodizioSel" required>
            <option v-for="r in rodizios" :key="r.id" :value="r.id">
              {{ r.nome }} · {{ formatarReais(r.preco_adulto) }}
            </option>
          </select>
        </label>
        <label>Adultos <input v-model.number="adultos" type="number" min="0" max="99" inputmode="numeric" /></label>
        <label v-if="rodizioEscolhido?.preco_crianca !== null">
          Crianças <input v-model.number="criancas" type="number" min="0" max="99" inputmode="numeric" />
        </label>
        <button type="submit" class="primario" :disabled="ocupado || !rodizioSel">
          {{ sessao.rodizio ? 'Atualizar rodízio' : 'Começar rodízio' }}
        </button>
        <button v-if="sessao.rodizio" type="button" :disabled="ocupado" @click="salvarRodizio(true)">
          Tirar do rodízio
        </button>
      </template>
    </form>

    <section v-if="painel === 'transferir'" class="painel" aria-label="Transferir para">
      <p>Levar a conta inteira para:</p>
      <p v-if="!destinosTransferir.length" class="vazio">Nenhuma mesa livre.</p>
      <div class="opcoes">
        <button v-for="m in destinosTransferir" :key="m.id" type="button" :disabled="ocupado" @click="transferir(m.id)">
          {{ m.identificador }}
        </button>
      </div>
    </section>

    <section v-if="painel === 'mover'" class="painel" aria-label="Passar itens para outra mesa">
      <MoverItens
        :pedidos="sessao.pedidos"
        :mesas="salao.mesas"
        :ponto-id="sessao.ponto.id"
        :ocupado="ocupado"
        @mover="moverItens"
      />
    </section>

    <section v-if="painel === 'juntar'" class="painel" aria-label="Juntar mesas">
      <p>Trazer para a conta de {{ sessao.ponto.identificador }}:</p>
      <p v-if="!contasParaJuntar.length" class="vazio">Nenhuma outra conta aberta.</p>
      <label v-for="c in contasParaJuntar" :key="c.id" class="marcar">
        <input v-model="juntarSel" type="checkbox" :value="c.id" />
        {{ c.identificador }}<template v-if="c.nome_cliente"> ({{ c.nome_cliente }})</template> ·
        {{ formatarReais(c.total) }}
      </label>
      <button type="button" class="primario" :disabled="ocupado || !juntarSel.length" @click="juntar">
        Juntar {{ juntarSel.length || '' }} conta{{ juntarSel.length > 1 ? 's' : '' }}
      </button>
    </section>
  </template>

  <MotivoDialogo
    v-if="cancelando"
    :titulo="cancelando.tipo === 'item' ? `Cancelar ${cancelando.item.nome}` : `Recusar pedido #${numeroPedido(cancelando.pedido.numero)}`"
    :texto="cancelando.tipo === 'item' ? 'O item sai da conta. Fica registrado quem cancelou e o motivo.' : 'O pedido sai da conta e a cozinha não recebe.'"
    :acao="cancelando.tipo === 'item' ? 'Cancelar item' : 'Recusar pedido'"
    :ocupado="ocupado"
    @cancelar="cancelando = null"
    @confirmar="cancelar"
  />
  <MotivoDialogo
    v-if="presenteando"
    :titulo="`Cortesia: ${presenteando.nome}`"
    texto="O item fica na conta por R$ 0,00. Fica registrado quem deu e o motivo; o cliente não vê o motivo."
    acao="Dar cortesia"
    :sugestoes="['Aniversário', 'Demora no pedido', 'Erro da cozinha', 'Cliente especial']"
    :ocupado="ocupado"
    @cancelar="presenteando = null"
    @confirmar="darCortesia"
  />
</template>

<style scoped>
.urgente {
  color: var(--cor-erro);
}
.nota-interna {
  margin: 0.25rem 0;
  font-weight: 600;
}
.garcom {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  margin: 0.25rem 0;
}
.garcom button,
.garcom select {
  min-height: var(--toque-min);
}
.topo {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 0.5rem;
}
h2 {
  margin: 0;
}
.sub {
  margin: 0.25rem 0 0.75rem;
  color: var(--cor-texto-suave);
  font-size: 0.875rem;
}
.vazio {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.chamados {
  list-style: none;
  padding: 0;
}
.chamados li {
  display: flex;
  justify-content: space-between;
  align-items: center;
  background: var(--cor-erro-fundo);
  border-radius: var(--raio);
  padding: 0.5rem 0.75rem;
  margin-bottom: 0.375rem;
  font-weight: 600;
}
.pedido {
  border: 1px solid var(--cor-borda);
  border-left: 6px solid var(--cor-borda-campo);
  border-radius: var(--raio);
  padding: 0.75rem;
  margin-bottom: 0.5rem;
}
.pedido.aguardando_confirmacao {
  border-left-color: var(--cor-aviso-borda);
  background: var(--cor-aviso-fundo);
}
.pedido.recebido,
.pedido.em_preparo {
  border-left-color: var(--cor-primaria);
}
.pedido.pronto {
  border-left-color: var(--cor-sucesso);
}
.pedido.cancelado {
  opacity: 0.6;
}
.pedido header {
  display: flex;
  gap: 0.5rem;
  align-items: baseline;
  flex-wrap: wrap;
}
.status {
  font-weight: 600;
  font-size: 0.875rem;
}
.pedido header small {
  margin-left: auto;
  color: var(--cor-texto-suave);
}
.itens {
  list-style: none;
  padding: 0;
  margin: 0.5rem 0 0;
}
.itens li {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.25rem 0;
}
.itens li > div {
  flex: 1;
  display: flex;
  flex-direction: column;
}
.itens small {
  color: var(--cor-texto-suave);
}
.itens .cancelado span {
  text-decoration: line-through;
}
.motivo {
  color: var(--cor-erro) !important;
}
.obs {
  font-style: italic;
}
.mini {
  min-width: var(--toque-min);
  color: var(--cor-erro);
}
.pedido footer {
  display: flex;
  gap: 0.5rem;
  align-items: center;
  justify-content: flex-end;
  margin-top: 0.5rem;
}
.pedido footer span {
  margin-right: auto;
  font-weight: 600;
}
.totais {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 0.25rem 1rem;
  margin: 1rem 0;
}
.totais dd {
  margin: 0;
  text-align: right;
}
.totais .total {
  font-weight: 700;
  font-size: 1.125rem;
}
.acoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.painel {
  margin-top: 0.75rem;
  padding: 0.75rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.painel p {
  margin: 0;
}
.painel label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.painel label.marcar {
  flex-direction: row;
  align-items: center;
  min-height: var(--toque-min);
}
.opcoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem;
}
</style>
