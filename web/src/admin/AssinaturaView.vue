<script setup lang="ts">
/** Mensalidade da loja: plano, faturas e pagamento por Pix. */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarDataHora, formatarReais } from '@/shared/formato'
import { copiarTexto } from '@/shared/pix/pix'

interface Fatura {
  id: string
  competencia: string
  plano: string
  valor: string
  vencimento: string
  status: 'aberta' | 'paga' | 'cancelada'
  vencida: boolean
  modo: 'psp' | 'estatico' | null
  copia_cola: string | null
  qr_base64: string | null
  pix_expira_em: string | null
  pago_em: string | null
  simulavel: boolean
}
interface Assinatura {
  plano: 'free' | 'basico' | 'pro'
  valor_mensal: string
  dia_vencimento: number
  tolerancia_dias: number
  bloqueada: boolean
  pix_disponivel: boolean
  faturas: Fatura[]
}

const PLANOS = { free: 'Free', basico: 'Básico', pro: 'Pro' }
const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']

const dados = ref<Assinatura | null>(null)
const aberta = ref<Fatura | null>(null)
const erro = ref('')
const copiado = ref(false)
const ocupado = ref(false)
let consulta: ReturnType<typeof setInterval> | null = null

const emAberto = computed(() => dados.value?.faturas.filter((f) => f.status === 'aberta') ?? [])

function mes(iso: string): string {
  const [ano, m] = iso.split('-')
  return `${MESES[Number(m) - 1]}/${ano}`
}
function data(iso: string): string {
  const [ano, m, d] = iso.split('-')
  return `${d}/${m}/${ano}`
}

async function carregar(): Promise<void> {
  try {
    dados.value = await api<Assinatura>('/admin/assinatura')
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível carregar.'
  }
}

function pararConsulta(): void {
  if (consulta) clearInterval(consulta)
  consulta = null
}

async function verificar(): Promise<void> {
  if (!aberta.value) return
  const f = await api<Fatura>(`/admin/assinatura/faturas/${aberta.value.id}`)
  aberta.value = f
  if (f.status !== 'aberta') {
    pararConsulta()
    await carregar()
  }
}

async function pagar(f: Fatura): Promise<void> {
  erro.value = ''
  ocupado.value = true
  try {
    aberta.value = await api<Fatura>(`/admin/assinatura/faturas/${f.id}/pix`, { method: 'POST' })
    pararConsulta()
    if (aberta.value.modo === 'psp') consulta = setInterval(() => void verificar(), 5000)
  } catch (e) {
    erro.value = e instanceof ErroApi ? e.message : 'Não foi possível gerar o Pix.'
  } finally {
    ocupado.value = false
  }
}

async function copiar(): Promise<void> {
  if (!aberta.value?.copia_cola) return
  copiado.value = await copiarTexto(aberta.value.copia_cola)
  setTimeout(() => (copiado.value = false), 3000)
}

async function simular(): Promise<void> {
  if (!aberta.value) return
  aberta.value = await api<Fatura>(`/admin/assinatura/faturas/${aberta.value.id}/simular`, {
    method: 'POST',
  })
  pararConsulta()
  await carregar()
}

onMounted(carregar)
onBeforeUnmount(pararConsulta)
</script>

<template>
  <section class="assinatura">
    <h1>Assinatura</h1>
    <p v-if="erro" class="erro" role="alert">{{ erro }}</p>

    <template v-if="dados">
      <p v-if="dados.bloqueada" class="bloqueio" role="alert">
        ⚠ Mensalidade em atraso: os pedidos pelo QR Code estão bloqueados. A equipe continua
        lançando pedidos pelo atendente. Pague a fatura abaixo para liberar na hora.
      </p>

      <div class="plano">
        <p>
          Plano <strong>{{ PLANOS[dados.plano] }}</strong>
          <template v-if="Number(dados.valor_mensal) > 0">
            · {{ formatarReais(dados.valor_mensal) }} por mês, com vencimento no dia
            {{ dados.dia_vencimento }}
          </template>
          <template v-else> · sem mensalidade</template>
        </p>
        <p class="dica">Para mudar de plano, fale com a equipe da plataforma.</p>
      </div>

      <div v-if="aberta && aberta.status === 'aberta' && aberta.copia_cola" class="pix">
        <h2>Pix da fatura de {{ mes(aberta.competencia) }}</h2>
        <p class="valor">{{ formatarReais(aberta.valor) }}</p>
        <img
          v-if="aberta.qr_base64"
          :src="`data:image/png;base64,${aberta.qr_base64}`"
          alt="QR Code Pix"
          width="220"
          height="220"
        />
        <textarea readonly rows="3" :value="aberta.copia_cola" aria-label="Pix copia e cola" />
        <button type="button" class="primario" @click="copiar">
          {{ copiado ? '✓ Código copiado' : 'Copiar código Pix' }}
        </button>
        <p v-if="aberta.modo === 'psp'" class="dica" role="status">
          Aguardando a confirmação do banco… Esta tela atualiza sozinha.
        </p>
        <p v-else class="dica">
          Depois de pagar, a confirmação é feita pela equipe da plataforma, normalmente no mesmo
          dia.
        </p>
        <button v-if="aberta.simulavel" type="button" @click="simular">
          Simular pagamento (teste)
        </button>
      </div>
      <p v-else-if="aberta && aberta.status === 'paga'" class="ok" role="status">
        ✓ Fatura de {{ mes(aberta.competencia) }} paga. Obrigado!
      </p>

      <h2>Faturas</h2>
      <p v-if="!dados.faturas.length" class="dica">Nenhuma fatura até agora.</p>
      <table v-else>
        <thead>
          <tr>
            <th>Mês</th>
            <th>Valor</th>
            <th>Vencimento</th>
            <th>Situação</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="f in dados.faturas" :key="f.id">
            <td>{{ mes(f.competencia) }}</td>
            <td>{{ formatarReais(f.valor) }}</td>
            <td>{{ data(f.vencimento) }}</td>
            <td>
              <span v-if="f.status === 'paga'" class="paga"
                >✓ Paga<template v-if="f.pago_em">
                  em {{ formatarDataHora(f.pago_em) }}</template
                ></span
              >
              <span v-else-if="f.status === 'cancelada'">Cancelada</span>
              <span v-else-if="f.vencida" class="vencida">⚠ Vencida</span>
              <span v-else>Em aberto</span>
            </td>
            <td>
              <button
                v-if="f.status === 'aberta' && dados.pix_disponivel"
                type="button"
                class="primario"
                :disabled="ocupado"
                @click="pagar(f)"
              >
                Pagar com Pix
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="emAberto.length && !dados.pix_disponivel" class="dica">
        O pagamento por Pix ainda não está disponível. Fale com a equipe da plataforma.
      </p>
    </template>
  </section>
</template>

<style scoped>
.assinatura {
  display: grid;
  gap: 0.75rem;
  max-width: 720px;
}
.bloqueio {
  margin: 0;
  padding: 0.75rem;
  border-radius: var(--raio);
  background: var(--cor-erro-fundo);
  color: var(--cor-erro);
  font-weight: 600;
}
.plano p {
  margin: 0;
}
.dica {
  margin: 0;
  color: var(--cor-texto-suave);
}
.pix {
  display: grid;
  justify-items: center;
  gap: 0.5rem;
  padding: 1rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
}
.pix h2 {
  margin: 0;
}
.pix textarea {
  width: 100%;
}
.valor {
  margin: 0;
  font-size: 1.5rem;
  font-weight: 700;
}
img {
  image-rendering: pixelated;
  background: var(--cor-fundo);
}
table {
  width: 100%;
  border-collapse: collapse;
}
th,
td {
  text-align: left;
  padding: 0.5rem;
  border-bottom: 1px solid var(--cor-borda);
}
.paga,
.ok {
  color: var(--cor-sucesso);
}
.vencida {
  color: var(--cor-erro);
  font-weight: 600;
}
.erro {
  color: var(--cor-erro);
}
</style>
