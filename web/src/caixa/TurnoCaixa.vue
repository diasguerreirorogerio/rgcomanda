<script setup lang="ts">
/**
 * Turno do caixa: abrir com fundo de troco, sangria, suprimento e fechamento
 * com valor contado. O relatório de fechamento mostra os totais por forma de
 * pagamento e a diferença do dinheiro, e pode ser impresso em 80 mm.
 */
import { computed, nextTick, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { RODAPE } from '@/shared/brand'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { formatarDataHora, formatarHora, formatarReais } from '@/shared/formato'
import { diferenca, type Turno } from './caixa'
import ContagemCedulas from './ContagemCedulas.vue'

const props = defineProps<{ turno: Turno | null; nomeLoja: string }>()
const emit = defineEmits<{ mudou: [turno: Turno | null] }>()

const painel = ref<'sangria' | 'suprimento' | 'fechar' | null>(null)
const valorTexto = ref('')
const motivo = ref('')
const erro = ref<string | null>(null)
const ocupado = ref(false)
const relatorio = ref<Turno | null>(null)
const imprimindo = ref(false)
const contando = ref(false)
const cedulas = ref<Record<string, number>>({})

function contou(total: string, c: Record<string, number>): void {
  valorTexto.value = paraTexto(total)
  cedulas.value = c
}
function alternarContagem(): void {
  contando.value = !contando.value
  valorTexto.value = ''
  cedulas.value = {}
}

const valor = computed(() => paraDecimal(valorTexto.value))
const difPrevia = computed(() =>
  props.turno && painel.value === 'fechar' ? diferenca(valor.value, props.turno.resumo.dinheiro_esperado) : null,
)

function abrirPainel(p: typeof painel.value): void {
  painel.value = painel.value === p ? null : p
  valorTexto.value = ''
  motivo.value = ''
  erro.value = null
  contando.value = false
  cedulas.value = {}
}

async function enviar(fn: () => Promise<Turno>): Promise<Turno | null> {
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

async function abrir(): Promise<void> {
  const v = valorTexto.value.trim() ? valor.value : '0.00'
  if (!v) return void (erro.value = 'Valor inválido.')
  const t = await enviar(() => api<Turno>('/caixa/turnos', { method: 'POST', json: { valor_abertura: v } }))
  if (t) {
    valorTexto.value = ''
    emit('mudou', t)
  }
}

async function movimentar(): Promise<void> {
  if (!valor.value || Number(valor.value) <= 0) return void (erro.value = 'Informe o valor.')
  if (motivo.value.trim().length < 3) return void (erro.value = 'Informe o motivo.')
  const t = await enviar(() =>
    api<Turno>('/caixa/movimentos', {
      method: 'POST',
      json: { tipo: painel.value, valor: valor.value, motivo: motivo.value.trim() },
    }),
  )
  if (t) {
    painel.value = null
    emit('mudou', t)
  }
}

async function fechar(): Promise<void> {
  if (!props.turno) return
  if (!valor.value) return void (erro.value = 'Informe o dinheiro contado na gaveta.')
  const id = props.turno.id
  const t = await enviar(() =>
    api<Turno>(`/caixa/turnos/${id}/fechar`, { method: 'POST', json: { valor_contado: valor.value, ...(contando.value ? { cedulas: cedulas.value } : {}) } }),
  )
  if (t) {
    painel.value = null
    relatorio.value = t
    emit('mudou', null)
  }
}

async function imprimir(): Promise<void> {
  imprimindo.value = true
  await nextTick()
  window.print()
  imprimindo.value = false
}

function sangriaSugerida(): void {
  painel.value = null
  abrirPainel('sangria')
  valorTexto.value = paraTexto(props.turno!.sangria_sugerida!)
  motivo.value = 'Gaveta acima do limite'
}

const sinal = (v: string | null) => (v && Number(v) > 0 ? `+${formatarReais(v)}` : formatarReais(v ?? '0'))
</script>

<template>
  <section class="turno" aria-label="Turno do caixa">
    <form v-if="!turno" class="abrir" @submit.prevent="abrir">
      <strong>Caixa fechado.</strong>
      <label>
        Fundo de troco
        <input v-model="valorTexto" inputmode="decimal" name="fundo" placeholder="0,00" />
      </label>
      <button type="submit" class="primario" :disabled="ocupado">Abrir caixa</button>
    </form>
    <template v-else>
      <div class="info">
        <strong>● Caixa aberto</strong>
        <span>desde {{ formatarHora(turno.aberto_em) }}<template v-if="turno.aberto_por"> · {{ turno.aberto_por }}</template></span>
        <span>Recebido {{ formatarReais(turno.resumo.total_recebido) }}</span>
        <span>Dinheiro na gaveta ≈ {{ formatarReais(turno.resumo.dinheiro_esperado) }}</span>
      </div>
      <div class="botoes">
        <button type="button" :aria-expanded="painel === 'suprimento'" @click="abrirPainel('suprimento')">Suprimento</button>
        <button type="button" :aria-expanded="painel === 'sangria'" @click="abrirPainel('sangria')">Sangria</button>
        <button type="button" :aria-expanded="painel === 'fechar'" @click="abrirPainel('fechar')">Fechar caixa</button>
      </div>
    </template>
    <p v-if="turno?.sangria_sugerida && painel === null" class="aviso-gaveta" role="status">
      ⚠ Muito dinheiro na gaveta. Sugestão: retirar {{ formatarReais(turno.sangria_sugerida) }}.
      <button type="button" @click="sangriaSugerida">Fazer sangria</button>
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

    <form v-if="turno && (painel === 'sangria' || painel === 'suprimento')" class="painel" @submit.prevent="movimentar">
      <h3>{{ painel === 'sangria' ? 'Sangria (retirada da gaveta)' : 'Suprimento (reforço de troco)' }}</h3>
      <label>Valor <input v-model="valorTexto" inputmode="decimal" name="valor-mov" /></label>
      <label>Motivo <input v-model="motivo" maxlength="200" name="motivo" /></label>
      <button type="submit" class="primario" :disabled="ocupado">Registrar</button>
    </form>

    <form v-if="turno && painel === 'fechar'" class="painel fechar" @submit.prevent="fechar">
      <h3>Fechar caixa</h3>
      <table>
        <tbody>
          <tr v-for="m in turno.resumo.por_metodo" :key="m.metodo">
            <td>{{ m.nome }} ({{ m.quantidade }})</td>
            <td class="num">{{ formatarReais(m.total) }}</td>
          </tr>
          <tr class="forte">
            <td>Total recebido</td>
            <td class="num">{{ formatarReais(turno.resumo.total_recebido) }}</td>
          </tr>
          <tr v-for="m in turno.resumo.fiado_recebido ?? []" :key="`f${m.metodo}`">
            <td>Fiado recebido em {{ m.nome }}<small v-if="m.metodo === 'dinheiro'"> (já nos suprimentos)</small></td>
            <td class="num">{{ formatarReais(m.total) }}</td>
          </tr>
        </tbody>
      </table>
      <p>
        Fundo {{ formatarReais(turno.resumo.valor_abertura) }} + dinheiro
        {{ formatarReais(turno.resumo.por_metodo.find((m) => m.metodo === 'dinheiro')?.total ?? '0') }} +
        suprimentos {{ formatarReais(turno.resumo.suprimentos) }} − sangrias {{ formatarReais(turno.resumo.sangrias) }}
        <template v-if="Number(turno.resumo.estornos_dinheiro ?? 0) > 0">
          − estornos {{ formatarReais(turno.resumo.estornos_dinheiro!) }}
        </template>
        = <strong>{{ formatarReais(turno.resumo.dinheiro_esperado) }}</strong> esperados na gaveta.
      </p>
      <button type="button" :aria-expanded="contando" @click="alternarContagem">
        {{ contando ? 'Digitar o total' : 'Contar por notas e moedas' }}
      </button>
      <ContagemCedulas v-if="contando" @mudou="contou" />
      <label>
        Dinheiro contado
        <input v-model="valorTexto" inputmode="decimal" name="contado" :readonly="contando" />
      </label>
      <p v-if="difPrevia !== null" :class="['dif', Number(difPrevia) === 0 ? 'ok' : 'alerta']">
        Diferença: {{ sinal(difPrevia) }}
        {{ Number(difPrevia) === 0 ? '(bateu)' : Number(difPrevia) > 0 ? '(sobra)' : '(falta)' }}
      </p>
      <button type="submit" class="primario" :disabled="ocupado">Confirmar fechamento</button>
    </form>

    <div v-if="relatorio" class="painel relatorio" role="region" aria-label="Relatório do fechamento">
      <h3>Caixa fechado às {{ relatorio.fechado_em ? formatarHora(relatorio.fechado_em) : '' }}</h3>
      <table>
        <tbody>
          <tr v-for="m in relatorio.resumo.por_metodo" :key="m.metodo">
            <td>{{ m.nome }}</td>
            <td class="num">{{ formatarReais(m.total) }}</td>
          </tr>
          <tr class="forte">
            <td>Total</td>
            <td class="num">{{ formatarReais(relatorio.resumo.total_recebido) }}</td>
          </tr>
          <tr v-for="m in relatorio.resumo.fiado_recebido ?? []" :key="`f${m.metodo}`">
            <td>Fiado recebido em {{ m.nome }}<small v-if="m.metodo === 'dinheiro'"> (já nos suprimentos)</small></td>
            <td class="num">{{ formatarReais(m.total) }}</td>
          </tr>
          <tr>
            <td>Dinheiro esperado</td>
            <td class="num">{{ formatarReais(relatorio.resumo.dinheiro_esperado) }}</td>
          </tr>
          <tr>
            <td>Dinheiro contado</td>
            <td class="num">{{ formatarReais(relatorio.valor_contado ?? '0') }}</td>
          </tr>
          <tr class="forte">
            <td>Diferença</td>
            <td class="num">{{ sinal(relatorio.diferenca) }}</td>
          </tr>
        </tbody>
      </table>
      <div class="botoes">
        <button type="button" @click="imprimir">🖨 Imprimir</button>
        <button type="button" @click="relatorio = null">Fechar</button>
      </div>
    </div>

    <Teleport to="body">
      <div v-if="imprimindo && relatorio" class="impressao">
        <p class="i-centro"><strong>{{ nomeLoja }}</strong></p>
        <p class="i-centro">Fechamento de caixa</p>
        <p>Abertura: {{ formatarDataHora(relatorio.aberto_em) }} {{ relatorio.aberto_por ?? '' }}</p>
        <p>Fechamento: {{ relatorio.fechado_em ? formatarDataHora(relatorio.fechado_em) : '' }} {{ relatorio.fechado_por ?? '' }}</p>
        <hr />
        <p v-for="m in relatorio.resumo.por_metodo" :key="m.metodo" class="i-linha">
          <span>{{ m.nome }} ({{ m.quantidade }})</span><span>{{ formatarReais(m.total) }}</span>
        </p>
        <p class="i-linha"><strong>Total</strong><strong>{{ formatarReais(relatorio.resumo.total_recebido) }}</strong></p>
        <p v-for="m in relatorio.resumo.fiado_recebido ?? []" :key="`f${m.metodo}`" class="i-linha">
          <span>Fiado recebido: {{ m.nome }}</span><span>{{ formatarReais(m.total) }}</span>
        </p>
        <hr />
        <p class="i-linha"><span>Fundo de troco</span><span>{{ formatarReais(relatorio.resumo.valor_abertura) }}</span></p>
        <p class="i-linha"><span>Suprimentos</span><span>{{ formatarReais(relatorio.resumo.suprimentos) }}</span></p>
        <p class="i-linha"><span>Sangrias</span><span>− {{ formatarReais(relatorio.resumo.sangrias) }}</span></p>
        <p v-if="Number(relatorio.resumo.estornos_dinheiro ?? 0) > 0" class="i-linha">
          <span>Estornos em dinheiro</span><span>− {{ formatarReais(relatorio.resumo.estornos_dinheiro!) }}</span>
        </p>
        <p class="i-linha"><span>Esperado em dinheiro</span><span>{{ formatarReais(relatorio.resumo.dinheiro_esperado) }}</span></p>
        <p class="i-linha"><span>Contado</span><span>{{ formatarReais(relatorio.valor_contado ?? '0') }}</span></p>
        <p v-for="c in relatorio.resumo.cedulas ?? []" :key="c.valor" class="i-linha">
          <span>{{ c.quantidade }} × {{ formatarReais(c.valor) }}</span>
        </p>
        <p class="i-linha"><strong>Diferença</strong><strong>{{ sinal(relatorio.diferenca) }}</strong></p>
        <p v-if="relatorio.resumo.estornados" class="i-linha"><span>Estornos</span><span>{{ relatorio.resumo.estornados }}</span></p>
        <p class="i-aviso">NÃO É DOCUMENTO FISCAL</p>
        <p class="i-centro">{{ RODAPE }}</p>
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
.aviso-gaveta {
  margin: 0.5rem 0 0;
  padding: 0.5rem 0.75rem;
  border-radius: var(--raio);
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
  font-weight: 600;
}
.turno {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.75rem 1rem;
  margin-bottom: 1rem;
  background: var(--cor-fundo);
}
.abrir,
.info {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem 1.25rem;
}
.abrir label {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.abrir input {
  width: 7rem;
}
.info strong {
  color: var(--cor-sucesso);
}
.botoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem;
  margin-top: 0.5rem;
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.painel {
  margin-top: 0.75rem;
  background: var(--cor-fundo);
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.75rem;
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  max-width: 32rem;
}
.painel h3 {
  margin: 0;
  font-size: 1rem;
}
.painel label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  font-weight: 600;
}
.painel p {
  margin: 0;
}
table {
  width: 100%;
  border-collapse: collapse;
}
td {
  padding: 0.25rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.num {
  text-align: right;
}
.forte td {
  font-weight: 700;
}
.dif {
  font-weight: 700;
}
.dif.ok {
  color: var(--cor-sucesso);
}
.dif.alerta {
  color: var(--cor-erro);
}
</style>
