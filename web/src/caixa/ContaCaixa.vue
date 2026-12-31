<script setup lang="ts">
/**
 * Uma conta no caixa: itens, taxa (o cliente pode recusar), desconto (gerente),
 * pagamentos mistos e parciais, divisão por pessoas ou por itens, troco,
 * estorno (gerente), fechamento e impressão da conferência.
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { useAuth } from '@/shared/auth'
import { RODAPE } from '@/shared/brand'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { formatarDataHora, formatarHora, formatarReais } from '@/shared/formato'
import { formatarQuantidade } from '@/cliente/centavos'
import { porPessoa } from '@/cliente/porPessoa'
import QrPix from '@/shared/pix/QrPix.vue'
import FiadoConta from './FiadoConta.vue'
import EntregaInfo from '@/shared/EntregaInfo.vue'
import {
  METODOS,
  STATUS_NFCE,
  itensAtivos,
  tefTerminou,
  sugestoesRecebido,
  troco,
  type Conta,
  type Metodo,
  type PagamentoConta,
  type Parte,
  type TransacaoTef,
} from './caixa'

const props = defineProps<{ conta: Conta; turnoAberto: boolean; nomeLoja: string }>()
const emit = defineEmits<{ atualizada: [conta: Conta]; fechada: [conta: Conta] }>()
const auth = useAuth()

const gerente = computed(() => ['gerente', 'dono'].includes(auth.usuario?.perfil ?? ''))
const ativa = computed(() => ['aberta', 'conta_solicitada'].includes(props.conta.status))
const quitada = computed(() => Number(props.conta.pendente) <= 0)

const metodo = ref<Metodo>('dinheiro')
const valorTexto = ref('')
const recebidoTexto = ref('')
const descricao = ref<string | null>(null)
const erro = ref<string | null>(null)
const ocupado = ref(false)
const ultimoTroco = ref<string | null>(null)
const modoDivisao = ref<'pessoas' | 'itens' | null>(null)
const pessoas = ref(2)
const partes = ref<Parte[]>([])
const itensSel = ref<string[]>([])
const pessoasDaConta = computed(() => porPessoa(props.conta.pedidos))
const descontoTexto = ref('')
const editandoDesconto = ref(false)
const estornando = ref<PagamentoConta | null>(null)
const motivoEstorno = ref('')
const imprimindo = ref(false)

const valor = computed(() => paraDecimal(valorTexto.value))
const recebido = computed(() => paraDecimal(recebidoTexto.value))
const trocoPrevia = computed(() => (metodo.value === 'dinheiro' ? troco(valor.value, recebido.value) : null))
const notas = computed(() => sugestoesRecebido(valor.value))
const itens = computed(() => itensAtivos(props.conta))
const pagos = computed(() => props.conta.pagamentos.filter((p) => p.status === 'pago'))
const pixAguardando = computed(() =>
  props.conta.pagamentos.filter((p) => p.status === 'pendente' && p.pix),
)
/** Pix com QR na tela (a loja configurou Pix); senão, Pix é só registrado. */
const gerarQr = computed(() => metodo.value === 'pix_balcao' && !!props.conta.pix_modo && !pixManual.value)
const pixManual = ref(false)

// --- Cupom ----------------------------------------------------------------------------
const cupomTexto = ref('')
async function aplicarCupom(): Promise<void> {
  const codigo = cupomTexto.value.trim()
  if (codigo.length < 2) return
  const c = await fazer(() => api<Conta>(`${base.value}/cupom`, { method: 'POST', json: { codigo } }))
  if (c) {
    cupomTexto.value = ''
    emit('atualizada', c)
  }
}
async function tirarCupom(): Promise<void> {
  const c = await fazer(() => api<Conta>(`${base.value}/cupom`, { method: 'DELETE' }))
  if (c) emit('atualizada', c)
}

// --- Maquininha (TEF) -----------------------------------------------------------------
const tefLigado = computed(() => !!props.conta.tef_modo && props.conta.tef_modo !== 'desligado')
const cartao = computed(() => metodo.value === 'credito' || metodo.value === 'debito')
/** Cartão passado numa maquininha que não está ligada ao sistema: só registra. */
const cartaoManual = ref(false)
const parcelas = ref(1)
const tef = ref<TransacaoTef | null>(null)
let sondagemTef: ReturnType<typeof setInterval> | null = null

function pararTef(): void {
  if (sondagemTef) clearInterval(sondagemTef)
  sondagemTef = null
}

function acompanharTef(r: TransacaoTef & { conta: Conta }): void {
  tef.value = r
  if (!tefTerminou(r.status)) {
    sondagemTef ??= setInterval(() => void consultarTef(), 1500)
    return
  }
  pararTef()
  emit('atualizada', r.conta)
}

async function cobrarTef(): Promise<void> {
  if (!valor.value || Number(valor.value) <= 0) {
    erro.value = 'Informe o valor.'
    return
  }
  const r = await fazer(() =>
    api<TransacaoTef & { conta: Conta }>(`${base.value}/tef`, {
      method: 'POST',
      json: {
        metodo: metodo.value,
        valor: valor.value,
        parcelas: metodo.value === 'credito' ? parcelas.value : 1,
      },
    }),
  )
  if (r) acompanharTef(r)
}

async function consultarTef(): Promise<void> {
  if (!tef.value) return
  try {
    acompanharTef(await api<TransacaoTef & { conta: Conta }>(`/caixa/tef/${tef.value.id}`))
  } catch {
    // Rede instável: tenta de novo na próxima volta.
  }
}

async function cancelarTef(): Promise<void> {
  if (!tef.value) return
  const r = await fazer(() =>
    api<TransacaoTef & { conta: Conta }>(`/caixa/tef/${tef.value!.id}/cancelar`, { method: 'POST' }),
  )
  if (r) acompanharTef(r)
}

onBeforeUnmount(pararTef)
watch(
  () => props.conta.id,
  () => {
    pararTef()
    tef.value = null
  },
)

// --- NFC-e ----------------------------------------------------------------------------
async function emitirNfce(): Promise<void> {
  const c = await fazer(() => api<Conta>(`${base.value}/nfce`, { method: 'POST' }))
  if (c) emit('atualizada', c)
}

function preencher(v: string, desc: string | null = null): void {
  valorTexto.value = paraTexto(v)
  recebidoTexto.value = ''
  descricao.value = desc
}

watch(
  // Duas fontes, não um getter com lista: assim a recarga em tempo real com o
  // mesmo saldo não apaga o valor que o operador já preencheu.
  [() => props.conta.id, () => props.conta.pendente],
  () => {
    preencher(props.conta.pendente)
    erro.value = null
  },
  { immediate: true },
)
watch(
  () => props.conta.id,
  () => {
    modoDivisao.value = null
    partes.value = []
    itensSel.value = []
    ultimoTroco.value = null
    pessoas.value = props.conta.pessoas && props.conta.pessoas > 1 ? props.conta.pessoas : 2
  },
  { immediate: true },
)

async function fazer<T>(fn: () => Promise<T>): Promise<T | null> {
  if (ocupado.value) return null
  ocupado.value = true
  erro.value = null
  try {
    return await fn()
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível concluir.'
    return null
  } finally {
    ocupado.value = false
  }
}

const base = computed(() => `/caixa/sessoes/${props.conta.id}`)

async function pagar(): Promise<void> {
  if (!valor.value || Number(valor.value) <= 0) {
    erro.value = 'Informe o valor.'
    return
  }
  if (gerarQr.value) {
    const r = await fazer(() =>
      api<{ conta: Conta }>(`${base.value}/pagamentos/pix`, {
        method: 'POST',
        json: { valor: valor.value, ...(descricao.value ? { descricao: descricao.value } : {}) },
      }),
    )
    if (r) emit('atualizada', r.conta)
    return
  }
  if (metodo.value === 'dinheiro' && recebidoTexto.value && !recebido.value) {
    erro.value = 'Valor recebido inválido.'
    return
  }
  const r = await fazer(() =>
    api<{ troco: string; conta: Conta }>(`${base.value}/pagamentos`, {
      method: 'POST',
      json: {
        metodo: metodo.value,
        valor: valor.value,
        ...(metodo.value === 'dinheiro' && recebido.value ? { recebido: recebido.value } : {}),
        ...(descricao.value ? { descricao: descricao.value } : {}),
      },
    }),
  )
  if (!r) return
  ultimoTroco.value = Number(r.troco) > 0 ? r.troco : null
  if (descricao.value && partes.value.length) {
    // Parte recebida sai da lista.
    const i = partes.value.findIndex((p) => p.descricao === descricao.value)
    if (i >= 0) partes.value.splice(i, 1)
  }
  if (modoDivisao.value === 'itens') itensSel.value = []
  emit('atualizada', r.conta)
}

const telefoneFid = ref('')
async function identificarCliente(): Promise<void> {
  if (telefoneFid.value.replace(/\D/g, '').length < 10) {
    erro.value = 'Informe o celular com DDD.'
    return
  }
  const c = await fazer(() =>
    api<Conta>(`${base.value}/fidelidade`, { method: 'POST', json: { telefone: telefoneFid.value } }),
  )
  if (c) {
    telefoneFid.value = ''
    emit('atualizada', c)
  }
}
async function recarregarConta(): Promise<void> {
  const c = await fazer(() => api<Conta>(base.value))
  if (c) emit('atualizada', c)
}
const valeCodigo = ref('')
const valeValor = ref('')
const valeOk = ref('')
async function pagarComVale(): Promise<void> {
  valeOk.value = ''
  if (valeCodigo.value.replace(/[^0-9a-z]/gi, '').length !== 12) {
    erro.value = 'O código do vale tem 12 letras e números.'
    return
  }
  const valor = valeValor.value.trim().replace(',', '.')
  const r = await fazer(() =>
    api<{ valor: string; saldo_restante: string }>(`${base.value}/vale`, {
      method: 'POST',
      json: { codigo: valeCodigo.value, valor: valor || null },
    }),
  )
  if (!r) return
  valeOk.value = `Vale usado: ${formatarReais(r.valor)}. Ficou ${formatarReais(r.saldo_restante)} no vale.`
  valeCodigo.value = ''
  valeValor.value = ''
  const c = await fazer(() => api<Conta>(base.value))
  if (c) emit('atualizada', c)
}
async function usarCashback(): Promise<void> {
  const c = await fazer(() => api<Conta>(`${base.value}/cashback`, { method: 'POST', json: {} }))
  if (c) emit('atualizada', c)
}
async function desfazerCashback(): Promise<void> {
  const c = await fazer(() => api<Conta>(`${base.value}/cashback`, { method: 'DELETE' }))
  if (c) emit('atualizada', c)
}

async function definirTaxa(cobrar: boolean): Promise<void> {
  const c = await fazer(() => api<Conta>(`${base.value}/taxa`, { method: 'PUT', json: { cobrar_taxa: cobrar } }))
  if (c) emit('atualizada', c)
}

async function definirCouvert(cobrar: boolean): Promise<void> {
  const c = await fazer(() =>
    api<Conta>(`${base.value}/couvert`, { method: 'PUT', json: { cobrar_couvert: cobrar } }),
  )
  if (c) emit('atualizada', c)
}

async function salvarDesconto(): Promise<void> {
  const v = descontoTexto.value.trim() ? paraDecimal(descontoTexto.value) : '0.00'
  if (!v) {
    erro.value = 'Desconto inválido.'
    return
  }
  const c = await fazer(() => api<Conta>(`${base.value}/desconto`, { method: 'PUT', json: { valor: v } }))
  if (c) {
    editandoDesconto.value = false
    emit('atualizada', c)
  }
}

async function dividirPessoas(): Promise<void> {
  const r = await fazer(() =>
    api<{ partes: Parte[] }>(`${base.value}/divisao?pessoas=${pessoas.value}`),
  )
  if (r) {
    partes.value = r.partes
    if (r.partes[0]) preencher(r.partes[0].valor, r.partes[0].descricao)
  }
}

async function dividirItens(): Promise<void> {
  if (!itensSel.value.length) return
  const r = await fazer(() =>
    api<{ valor: string; descricao: string }>(`${base.value}/divisao/itens`, {
      method: 'POST',
      json: { itens: itensSel.value },
    }),
  )
  if (r) preencher(r.valor, r.descricao)
}

async function acaoPix(p: PagamentoConta, acao: 'confirmar' | 'consultar' | 'cancelar' | 'simular'): Promise<void> {
  const c = await fazer(() => api<Conta>(`/caixa/pagamentos/${p.id}/${acao}`, { method: 'POST' }))
  if (c) emit('atualizada', c)
}

async function estornar(): Promise<void> {
  const p = estornando.value
  if (!p || motivoEstorno.value.trim().length < 3) return
  const c = await fazer(() =>
    api<Conta>(`/caixa/pagamentos/${p.id}/estornar`, { method: 'POST', json: { motivo: motivoEstorno.value.trim() } }),
  )
  if (c) {
    estornando.value = null
    motivoEstorno.value = ''
    emit('atualizada', c)
  }
}

async function fechar(): Promise<void> {
  const c = await fazer(() => api<Conta>(`${base.value}/fechar`, { method: 'POST' }))
  if (c) emit('fechada', c)
}

/** Conta fechada por engano: gerente reabre, com motivo. */
const reabrindo = ref(false)
const motivoReabrir = ref('')
async function reabrir(): Promise<void> {
  const motivo = motivoReabrir.value.trim()
  if (motivo.length < 3) return
  const c = await fazer(() => api<Conta>(`${base.value}/reabrir`, { method: 'POST', json: { motivo } }))
  if (c) {
    reabrindo.value = false
    motivoReabrir.value = ''
    emit('atualizada', c)
  }
}

async function imprimir(): Promise<void> {
  imprimindo.value = true
  await nextTick()
  window.print()
  imprimindo.value = false
}

const qtd = (q: string, u: 'un' | 'kg') => (u === 'kg' ? formatarQuantidade(q, u) : `${formatarQuantidade(q, u)}×`)
</script>

<template>
  <section class="conta" :aria-label="`Conta ${conta.ponto.identificador}`">
    <header class="topo">
      <div>
        <h2>{{ conta.ponto.identificador }}</h2>
        <p class="sub">
          <template v-if="conta.status === 'conta_solicitada'">🧾 Conta pedida · </template>
          <template v-if="conta.status === 'fechada'">✓ Fechada {{ conta.fechada_em ? formatarHora(conta.fechada_em) : '' }} · </template>
          Aberta às {{ formatarHora(conta.aberta_em) }}
          <template v-if="conta.pessoas"> · {{ conta.pessoas }} pessoas</template>
          <template v-if="conta.nome_cliente"> · {{ conta.nome_cliente }}</template>
        </p>
        <p v-if="conta.nota_interna" class="sub"><strong>📌 {{ conta.nota_interna }}</strong></p>
        <EntregaInfo v-if="conta.entrega" :entrega="conta.entrega" />
      </div>
      <button type="button" @click="imprimir">🖨 Conferência</button>
    </header>

    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

    <div class="colunas">
      <div>
        <h3>Itens</h3>
        <table class="itens">
          <tbody>
            <template v-for="p in conta.pedidos" :key="p.id">
              <tr v-for="i in p.itens" :key="i.id" :class="{ cancelado: i.status === 'cancelado' || p.status === 'cancelado' }">
                <td class="sel" v-if="modoDivisao === 'itens'">
                  <input
                    v-if="i.status !== 'cancelado' && p.status !== 'cancelado'"
                    v-model="itensSel"
                    type="checkbox"
                    :value="i.id"
                    :aria-label="`Dividir: ${i.nome}`"
                  />
                </td>
                <td>
                  {{ qtd(i.quantidade, i.unidade) }} {{ i.nome }}
                  <small v-if="i.adicionais.length"> + {{ i.adicionais.map((a) => a.nome).join(', ') }}</small>
                  <small v-if="i.status === 'cancelado'"> (cancelado)</small>
                  <small v-else-if="i.cortesia"> (cortesia)</small>
                </td>
                <td class="num">{{ formatarReais(i.total) }}</td>
              </tr>
            </template>
          </tbody>
        </table>
        <p v-if="!itens.length" class="vazio">Nenhum item.</p>

        <dl class="totais">
          <dt>Subtotal</dt>
          <dd>{{ formatarReais(conta.subtotal) }}</dd>
          <template v-if="conta.rodizio">
            <dt>
              Rodízio {{ conta.rodizio.nome }} ({{ conta.rodizio.adultos }} ad.<template
                v-if="conta.rodizio.criancas"
                >, {{ conta.rodizio.criancas }} cri.</template
              >)
            </dt>
            <dd>{{ formatarReais(conta.rodizio.valor) }}</dd>
          </template>
          <template v-if="Number(conta.couvert) || conta.cobrar_couvert === false">
            <dt>Couvert artístico</dt>
            <dd>{{ formatarReais(conta.couvert ?? '0') }}</dd>
            <label v-if="ativa" class="recusa">
              <input
                type="checkbox"
                :checked="conta.cobrar_couvert === false"
                :disabled="ocupado"
                @change="definirCouvert(!($event.target as HTMLInputElement).checked)"
              />
              Tirar o couvert desta conta
            </label>
          </template>
          <template v-if="Number(conta.consumacao_complemento)">
            <dt>Consumação mínima (complemento)</dt>
            <dd>{{ formatarReais(conta.consumacao_complemento!) }}</dd>
          </template>
          <template v-if="Number(conta.taxa_entrega)">
            <dt>Taxa de entrega</dt>
            <dd>{{ formatarReais(conta.taxa_entrega!) }}</dd>
          </template>
          <template v-if="conta.ponto.tipo === 'mesa'">
            <dt>Taxa de serviço</dt>
            <dd>{{ formatarReais(conta.taxa_servico) }}</dd>
            <label v-if="ativa" class="recusa">
              <input
                type="checkbox"
                :checked="!conta.cobrar_taxa"
                :disabled="ocupado"
                @change="definirTaxa(!($event.target as HTMLInputElement).checked)"
              />
              Cliente recusou a taxa de serviço
            </label>
          </template>
          <dt>
            Desconto
            <button v-if="ativa && gerente && !editandoDesconto" type="button" class="link" @click="editandoDesconto = true; descontoTexto = paraTexto(conta.desconto)">
              alterar
            </button>
          </dt>
          <dd>
            <form v-if="editandoDesconto" class="desconto" @submit.prevent="salvarDesconto">
              <input v-model="descontoTexto" inputmode="decimal" aria-label="Desconto em reais" placeholder="0,00" />
              <button type="submit" :disabled="ocupado">OK</button>
            </form>
            <template v-else>− {{ formatarReais(conta.desconto) }}</template>
          </dd>
          <template v-if="conta.cupom_codigo">
            <dt>
              Cupom {{ conta.cupom_codigo }}
              <button v-if="ativa" type="button" class="link" :disabled="ocupado" @click="tirarCupom">tirar</button>
            </dt>
            <dd>− {{ formatarReais(conta.cupom_desconto ?? '0') }}</dd>
          </template>
          <template v-if="Number(conta.cashback_usado)">
            <dt>
              Cashback
              <button v-if="ativa" type="button" class="link" :disabled="ocupado" @click="desfazerCashback">
                desfazer
              </button>
            </dt>
            <dd>− {{ formatarReais(conta.cashback_usado!) }}</dd>
          </template>
          <dt class="total">Total</dt>
          <dd class="total">{{ formatarReais(conta.total) }}</dd>
          <dt>Pago</dt>
          <dd>{{ formatarReais(conta.total_pago) }}</dd>
          <dt class="falta">Falta</dt>
          <dd class="falta" data-teste="pendente">{{ formatarReais(conta.pendente) }}</dd>
        </dl>

        <div v-if="conta.fidelidade_ativa && (ativa || conta.fidelidade)" class="fidelidade">
          <template v-if="conta.fidelidade">
            <p>
              ⭐ {{ conta.fidelidade.nome || 'Cliente' }} · {{ conta.fidelidade.telefone }} · saldo
              <strong>{{ formatarReais(conta.fidelidade.saldo) }}</strong>
              <template v-if="Number(conta.fidelidade.previsto) > 0">
                · ganha {{ formatarReais(conta.fidelidade.previsto) }} ao fechar
              </template>
            </p>
            <button
              v-if="ativa && conta.fidelidade.pode_usar && Number(conta.pendente) > 0"
              type="button"
              :disabled="ocupado"
              @click="usarCashback"
            >
              Usar cashback
            </button>
          </template>
          <form v-else class="identificar" @submit.prevent="identificarCliente">
            <label>
              ⭐ Cashback: celular do cliente
              <input v-model="telefoneFid" type="tel" inputmode="tel" maxlength="20" placeholder="(62) 99999-0000" />
            </label>
            <button type="submit" :disabled="ocupado">Identificar</button>
          </form>
        </div>

        <FiadoConta
          v-if="ativa && turnoAberto && Number(conta.pendente) > 0"
          :key="conta.id"
          :sessao-id="conta.id"
          :pendente="conta.pendente"
          @pago="recarregarConta"
        />

        <form v-if="ativa && Number(conta.pendente) > 0" class="vale" @submit.prevent="pagarComVale">
          <label>
            🎁 Vale-presente
            <input v-model="valeCodigo" maxlength="20" autocomplete="off" placeholder="XXXX-XXXX-XXXX" />
          </label>
          <label>
            Valor (vazio = o que der)
            <input v-model="valeValor" inputmode="decimal" maxlength="10" placeholder="0,00" />
          </label>
          <button type="submit" :disabled="ocupado">Usar vale</button>
          <p v-if="valeOk" role="status">✓ {{ valeOk }}</p>
        </form>

        <form v-if="ativa && !conta.cupom_codigo" class="cupom" @submit.prevent="aplicarCupom">
          <label>
            🏷 Cupom
            <input v-model="cupomTexto" maxlength="30" autocomplete="off" placeholder="Código" />
          </label>
          <button type="submit" :disabled="ocupado || cupomTexto.trim().length < 2">Aplicar</button>
        </form>

        <section v-if="conta.nfce_ativa && conta.status === 'fechada'" class="nfce" aria-label="NFC-e">
          <h3>NFC-e</h3>
          <template v-if="conta.nfce">
            <p>
              <strong>{{ STATUS_NFCE[conta.nfce.status] ?? conta.nfce.status }}</strong>
              <template v-if="conta.nfce.numero"> · nº {{ conta.nfce.numero }} série {{ conta.nfce.serie }}</template>
              <template v-if="conta.nfce.ambiente === 'homologacao'"> · homologação (sem valor fiscal)</template>
            </p>
            <p v-if="conta.nfce.mensagem" class="dica">{{ conta.nfce.mensagem }}</p>
            <a v-if="conta.nfce.url_danfe" :href="conta.nfce.url_danfe" target="_blank" rel="noopener">Abrir DANFE</a>
          </template>
          <button
            v-if="!conta.nfce || ['pendente', 'rejeitada', 'erro'].includes(conta.nfce.status)"
            type="button"
            :disabled="ocupado"
            @click="emitirNfce"
          >
            {{ conta.nfce ? 'Tentar emitir de novo' : 'Emitir NFC-e' }}
          </button>
        </section>

        <section v-if="gerente && conta.status === 'fechada'" class="reabrir">
          <button v-if="!reabrindo" type="button" @click="reabrindo = true">Reabrir conta</button>
          <form v-else class="estorno" @submit.prevent="reabrir">
            <label>
              Por que reabrir? Os pagamentos continuam lançados.
              <input v-model="motivoReabrir" name="motivo-reabrir" maxlength="200" required />
            </label>
            <button type="button" @click="reabrindo = false">Voltar</button>
            <button type="submit" class="primario" :disabled="ocupado || motivoReabrir.trim().length < 3">
              Reabrir
            </button>
          </form>
        </section>

        <h3 v-if="conta.pagamentos.length">Pagamentos</h3>
        <ul class="pagamentos">
          <li v-for="p in conta.pagamentos" :key="p.id" :class="p.status">
            <span>
              {{ p.metodo_nome }}
              <small v-if="p.descricao">· {{ p.descricao }}</small>
              <small v-if="Number(p.troco) > 0">· recebido {{ formatarReais(p.recebido!) }}, troco {{ formatarReais(p.troco) }}</small>
              <small v-if="p.status === 'estornado'">· estornado: {{ p.motivo_estorno }}</small>
              <small v-if="p.status === 'pendente'">· aguardando pagamento</small>
              <small v-if="p.status === 'expirado'">· não pago (expirou)</small>
            </span>
            <span class="num">{{ formatarReais(p.valor) }}</span>
            <button
              v-if="gerente && ativa && p.status === 'pago'"
              type="button"
              class="link"
              :aria-label="`Estornar ${p.metodo_nome} ${formatarReais(p.valor)}`"
              @click="estornando = p"
            >
              estornar
            </button>
            <button
              v-if="ativa && p.status === 'expirado' && p.pix?.modo === 'estatico'"
              type="button"
              class="link"
              :disabled="ocupado"
              @click="acaoPix(p, 'confirmar')"
            >
              recebido mesmo assim
            </button>
          </li>
        </ul>
        <form v-if="estornando" class="estorno" @submit.prevent="estornar">
          <label>
            Motivo do estorno de {{ estornando.metodo_nome }} {{ formatarReais(estornando.valor) }}
            <input v-model="motivoEstorno" maxlength="200" required />
          </label>
          <button type="button" @click="estornando = null">Voltar</button>
          <button type="submit" class="perigo" :disabled="ocupado || motivoEstorno.trim().length < 3">Estornar</button>
        </form>
      </div>

      <div v-if="ativa" class="receber">
        <section v-for="p in pixAguardando" :key="p.id" class="pix-aguardando" aria-label="Pix aguardando">
          <h3>Pix aguardando {{ p.metodo === 'pix_online' ? '(celular do cliente)' : '' }}</h3>
          <QrPix v-if="p.pix && p.metodo === 'pix_balcao'" :pix="p.pix" />
          <p v-else class="num">{{ formatarReais(p.valor) }}</p>
          <p v-if="p.pix?.modo === 'psp'" class="dica" role="status">
            Confirma sozinho quando o banco avisar.
          </p>
          <p v-else class="dica">Confira no extrato da loja antes de confirmar.</p>
          <div class="linha">
            <button
              v-if="p.pix?.modo === 'estatico'"
              type="button"
              class="primario"
              :disabled="ocupado"
              @click="acaoPix(p, 'confirmar')"
            >
              ✓ Pix recebido
            </button>
            <button v-else type="button" :disabled="ocupado" @click="acaoPix(p, 'consultar')">
              Consultar banco
            </button>
            <button v-if="p.pix?.simulavel" type="button" class="dev" :disabled="ocupado" @click="acaoPix(p, 'simular')">
              Simular pagamento
            </button>
            <button type="button" class="perigo" :disabled="ocupado" @click="acaoPix(p, 'cancelar')">Cancelar</button>
          </div>
        </section>
        <p v-if="!turnoAberto" class="aviso">Abra o caixa para registrar pagamentos.</p>
        <template v-else-if="!quitada">
          <h3>Receber</h3>
          <div class="divisao" role="group" aria-label="Dividir conta">
            <button type="button" :aria-pressed="modoDivisao === null" @click="modoDivisao = null; partes = []; preencher(conta.pendente)">
              Total
            </button>
            <button type="button" :aria-pressed="modoDivisao === 'pessoas'" @click="modoDivisao = 'pessoas'">Por pessoas</button>
            <button type="button" :aria-pressed="modoDivisao === 'itens'" @click="modoDivisao = 'itens'; partes = []">Por itens</button>
          </div>
          <div v-if="modoDivisao === 'pessoas'" class="linha">
            <label>Pessoas <input v-model.number="pessoas" type="number" min="1" max="50" inputmode="numeric" /></label>
            <button type="button" :disabled="ocupado" @click="dividirPessoas">Dividir {{ formatarReais(conta.pendente) }}</button>
          </div>
          <ul v-if="partes.length" class="partes">
            <li v-for="p in partes" :key="p.descricao">
              <button type="button" :aria-pressed="descricao === p.descricao" @click="preencher(p.valor, p.descricao)">
                {{ p.descricao }}: {{ formatarReais(p.valor) }}
              </button>
            </li>
          </ul>
          <div v-if="modoDivisao === 'itens' && pessoasDaConta.length" class="linha" role="group" aria-label="Marcar os itens de">
            <button v-for="g in pessoasDaConta" :key="g.nome" type="button" @click="itensSel = [...g.itens]; dividirItens()">
              👤 {{ g.nome }}
            </button>
          </div>
          <div v-if="modoDivisao === 'itens'" class="linha">
            <span>{{ itensSel.length }} {{ itensSel.length === 1 ? 'item marcado' : 'itens marcados' }}</span>
            <button type="button" :disabled="ocupado || !itensSel.length" @click="dividirItens">Calcular</button>
          </div>

          <form class="pagamento" @submit.prevent="pagar">
            <div class="metodos" role="radiogroup" aria-label="Forma de pagamento">
              <button
                v-for="m in METODOS"
                :key="m.id"
                type="button"
                role="radio"
                :aria-checked="metodo === m.id"
                @click="metodo = m.id"
              >
                <span aria-hidden="true">{{ m.icone }}</span> {{ m.nome }}
              </button>
            </div>
            <p v-if="descricao" class="desc">{{ descricao }}</p>
            <label>
              Valor
              <input v-model="valorTexto" inputmode="decimal" name="valor" autocomplete="off" />
            </label>
            <template v-if="metodo === 'dinheiro'">
              <label>
                Recebido
                <input v-model="recebidoTexto" inputmode="decimal" name="recebido" autocomplete="off" placeholder="igual ao valor" />
              </label>
              <div class="notas">
                <button v-for="n in notas" :key="n" type="button" @click="recebidoTexto = paraTexto(n)">
                  {{ formatarReais(n) }}
                </button>
              </div>
              <p v-if="trocoPrevia" class="troco">Troco: <strong>{{ formatarReais(trocoPrevia) }}</strong></p>
            </template>
            <template v-if="cartao && tefLigado">
              <label v-if="metodo === 'credito' && (conta.tef_parcelas_max ?? 1) > 1 && !cartaoManual">
                Parcelas
                <select v-model.number="parcelas">
                  <option v-for="n in conta.tef_parcelas_max" :key="n" :value="n">{{ n === 1 ? 'À vista' : `${n}x` }}</option>
                </select>
              </label>
              <label class="manual">
                <input v-model="cartaoManual" type="checkbox" />
                Passei em outra maquininha (só registrar)
              </label>
            </template>
            <p v-else-if="cartao" class="dica">Passe o cartão na maquininha e confirme aqui.</p>
            <template v-if="metodo === 'pix_balcao' && conta.pix_modo">
              <label class="manual">
                <input v-model="pixManual" type="checkbox" />
                Cliente já pagou o Pix sem o QR desta tela (só registrar)
              </label>
            </template>
            <button
              v-if="cartao && tefLigado && !cartaoManual"
              type="button"
              class="primario grande"
              :disabled="ocupado || (!!tef && !tefTerminou(tef.status))"
              @click="cobrarTef"
            >
              💳 Cobrar na maquininha {{ valor ? formatarReais(valor) : '' }}
            </button>
            <button v-else type="submit" class="primario grande" :disabled="ocupado">
              {{ gerarQr ? 'Gerar QR Pix de' : 'Registrar' }} {{ valor ? formatarReais(valor) : '' }}
            </button>
          </form>
        </template>
        <section v-if="tef" class="tef" role="status" aria-label="Maquininha">
          <template v-if="!tefTerminou(tef.status)">
            <p>💳 Aguardando a maquininha: {{ formatarReais(tef.valor) }}. Peça ao cliente para passar o cartão.</p>
            <button type="button" class="perigo" :disabled="ocupado" @click="cancelarTef">Cancelar cobrança</button>
          </template>
          <p v-else-if="tef.status === 'aprovada'">
            ✓ Aprovado {{ tef.bandeira ?? '' }} · NSU {{ tef.nsu }} · autorização {{ tef.autorizacao }}
          </p>
          <p v-else-if="tef.status === 'negada'" class="erro">✕ Negado: {{ tef.mensagem ?? 'cartão recusado' }}</p>
          <p v-else>Cobrança cancelada.</p>
        </section>
        <p v-if="ultimoTroco" class="troco destaque" role="status">Troco a devolver: {{ formatarReais(ultimoTroco) }}</p>
        <button v-if="quitada" type="button" class="primario grande" :disabled="ocupado" @click="fechar">
          ✓ Fechar conta
        </button>
      </div>
    </div>

    <Teleport to="body">
      <div v-if="imprimindo" class="impressao">
        <p class="i-centro"><strong>{{ nomeLoja }}</strong></p>
        <p class="i-centro">Conferência de conta</p>
        <p class="i-grande i-centro">{{ conta.ponto.identificador }}</p>
        <p>{{ formatarDataHora(new Date()) }}</p>
        <p v-if="conta.nome_cliente">{{ conta.nome_cliente }}</p>
        <hr />
        <p v-for="i in itens" :key="i.id" class="i-linha">
          <span>{{ qtd(i.quantidade, i.unidade) }} {{ i.nome }}</span><span>{{ i.cortesia ? 'Cortesia' : formatarReais(i.total) }}</span>
        </p>
        <hr />
        <p class="i-linha"><span>Subtotal</span><span>{{ formatarReais(conta.subtotal) }}</span></p>
        <template v-if="conta.entrega">
          <p>{{ conta.entrega.modalidade === 'entrega' ? 'Entrega' : 'Retirada' }} · {{ conta.entrega.telefone }}</p>
          <p v-if="conta.entrega.endereco">
            {{ conta.entrega.endereco }}<template v-if="conta.entrega.complemento">, {{ conta.entrega.complemento }}</template>
            · {{ conta.entrega.bairro }}
          </p>
        </template>
        <p v-if="Number(conta.taxa_entrega)" class="i-linha">
          <span>Taxa de entrega</span><span>{{ formatarReais(conta.taxa_entrega!) }}</span>
        </p>
        <p v-if="conta.rodizio" class="i-linha">
          <span>Rodízio {{ conta.rodizio.nome }}</span><span>{{ formatarReais(conta.rodizio.valor) }}</span>
        </p>
        <p v-if="Number(conta.couvert)" class="i-linha">
          <span>Couvert artístico</span><span>{{ formatarReais(conta.couvert!) }}</span>
        </p>
        <p v-if="Number(conta.consumacao_complemento)" class="i-linha">
          <span>Consumação mínima</span><span>{{ formatarReais(conta.consumacao_complemento!) }}</span>
        </p>
        <p v-if="Number(conta.taxa_servico)" class="i-linha">
          <span>Taxa de serviço (opcional)</span><span>{{ formatarReais(conta.taxa_servico) }}</span>
        </p>
        <p v-if="Number(conta.desconto)" class="i-linha"><span>Desconto</span><span>− {{ formatarReais(conta.desconto) }}</span></p>
        <p v-if="Number(conta.cashback_usado)" class="i-linha"><span>Cashback</span><span>− {{ formatarReais(conta.cashback_usado!) }}</span></p>
        <p class="i-linha"><strong>TOTAL</strong><strong>{{ formatarReais(conta.total) }}</strong></p>
        <template v-if="pagos.length">
          <p v-for="p in pagos" :key="p.id" class="i-linha"><span>{{ p.metodo_nome }}</span><span>{{ formatarReais(p.valor) }}</span></p>
          <p class="i-linha"><span>Falta</span><span>{{ formatarReais(conta.pendente) }}</span></p>
        </template>
        <p v-if="conta.pessoas && conta.pessoas > 1" class="i-linha">
          <span>Por pessoa ({{ conta.pessoas }})</span><span>≈ {{ formatarReais((Number(conta.total) / conta.pessoas).toFixed(2)) }}</span>
        </p>
        <p class="i-aviso">NÃO É DOCUMENTO FISCAL</p>
        <p class="i-centro">{{ RODAPE }}</p>
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
.cupom,
.vale,
.nfce,
.tef {
  margin: 0.75rem 0;
}
.cupom,
.vale {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: flex-end;
}
.cupom input,
.vale input:first-of-type {
  text-transform: uppercase;
}
.tef {
  background: var(--cor-fundo-suave);
  border-radius: var(--raio);
  padding: 0.5rem 0.75rem;
}
.fidelidade {
  border: 1px dashed var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.5rem 0.75rem;
  margin: 0.75rem 0;
}
.fidelidade p {
  margin: 0 0 0.5rem;
}
.identificar {
  display: flex;
  gap: 0.5rem;
  align-items: end;
  flex-wrap: wrap;
}
.identificar label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.pix-aguardando {
  border: 2px solid var(--cor-sucesso);
  border-radius: var(--raio);
  padding: 0.75rem;
  margin-bottom: 1rem;
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.pix-aguardando h3 {
  margin: 0;
}
.pix-aguardando .linha {
  flex-wrap: wrap;
}
.dev {
  border-style: dashed;
}
.pagamento .manual {
  flex-direction: row;
  display: flex;
  gap: 0.5rem;
  align-items: center;
  font-size: 0.875rem;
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
h3 {
  font-size: 1rem;
  margin: 1rem 0 0.5rem;
}
.sub {
  margin: 0.25rem 0 0;
  color: var(--cor-texto-suave);
  font-size: 0.875rem;
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.aviso {
  background: var(--cor-aviso-fundo);
  padding: 0.75rem;
  border-radius: var(--raio);
  font-weight: 600;
}
.vazio {
  color: var(--cor-texto-suave);
}
.colunas {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(16rem, 22rem);
  gap: 1.5rem;
}
@media (max-width: 800px) {
  .colunas {
    grid-template-columns: 1fr;
  }
}
.itens {
  width: 100%;
  border-collapse: collapse;
}
.itens td {
  padding: 0.25rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.itens small {
  color: var(--cor-texto-suave);
}
.itens .cancelado td {
  text-decoration: line-through;
  color: var(--cor-texto-suave);
}
.sel {
  width: 2.5rem;
}
.sel input {
  width: 1.25rem;
  height: 1.25rem;
}
.num {
  text-align: right;
  white-space: nowrap;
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
.totais .falta {
  font-weight: 700;
  font-size: 1.25rem;
  color: var(--cor-primaria-escura);
}
.recusa {
  grid-column: 1 / -1;
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-height: var(--toque-min);
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
}
.recusa input {
  width: 1.25rem;
  height: 1.25rem;
  min-height: 0;
}
.link {
  min-height: auto;
  min-width: auto;
  border: 0;
  background: none;
  color: var(--cor-primaria-escura);
  text-decoration: underline;
  padding: 0 0.25rem;
  font-size: 0.875rem;
}
.desconto {
  display: flex;
  gap: 0.25rem;
}
.desconto input {
  width: 6rem;
}
.pagamentos {
  list-style: none;
  padding: 0;
}
.pagamentos li {
  display: flex;
  gap: 0.5rem;
  align-items: baseline;
  padding: 0.25rem 0;
}
.pagamentos li > span:first-child {
  flex: 1;
}
.pagamentos .estornado {
  color: var(--cor-texto-suave);
  text-decoration: line-through;
}
.estorno {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: flex-end;
}
.estorno label {
  flex: 1 1 100%;
  display: flex;
  flex-direction: column;
}
.perigo {
  background: var(--cor-erro);
  color: #fff;
  border-color: var(--cor-erro);
}
.receber {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 1rem;
  align-self: start;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.receber h3 {
  margin: 0;
}
.divisao,
.metodos {
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem;
}
.divisao button[aria-pressed='true'],
.metodos button[aria-checked='true'],
.partes button[aria-pressed='true'] {
  background: var(--cor-primaria);
  color: #fff;
  border-color: var(--cor-primaria);
}
.metodos button {
  flex: 1 1 30%;
}
.linha {
  display: flex;
  gap: 0.5rem;
  align-items: flex-end;
  justify-content: space-between;
}
.linha input {
  width: 4.5rem;
}
.partes {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.partes button {
  width: 100%;
}
.pagamento {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.pagamento label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  font-weight: 600;
}
.pagamento input {
  font-size: 1.25rem;
  min-height: var(--toque-min);
  padding: 0 0.5rem;
}
.notas {
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem;
}
.desc,
.dica {
  margin: 0;
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
}
.troco {
  margin: 0;
  font-size: 1.125rem;
}
.troco.destaque {
  background: var(--cor-sucesso-fundo);
  padding: 0.75rem;
  border-radius: var(--raio);
  font-weight: 700;
}
.grande {
  min-height: 52px;
  font-size: 1.0625rem;
}
</style>
