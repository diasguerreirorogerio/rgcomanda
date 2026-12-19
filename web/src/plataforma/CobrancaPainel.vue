<script setup lang="ts">
/** Plataforma: preços dos planos, Pix da plataforma e faturas das lojas. */
import { computed, onMounted, reactive, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { formatarReais } from '@/shared/formato'

type Plano = 'free' | 'basico' | 'pro'
interface Cobranca {
  precos: Record<Plano, string>
  dia_vencimento: number
  tolerancia_dias: number
  pix: {
    modo: 'desligado' | 'estatico' | 'psp'
    psp: 'fake' | 'efi'
    chave: string
    nome_recebedor: string
    cidade: string
    credenciais: Record<string, boolean | string | null>
    url_webhook: string | null
    ativo: boolean
  }
  psps: { id: string; nome: string }[]
}
interface Fatura {
  id: string
  loja_nome: string
  loja_slug: string
  loja_bloqueada: boolean
  competencia: string
  plano: Plano
  valor: string
  vencimento: string
  status: 'aberta' | 'paga' | 'cancelada'
  vencida: boolean
  modo: 'psp' | 'estatico' | null
  pago_em: string | null
  pago_manual: boolean
}

const emit = defineEmits<{ mudou: [] }>()

const PLANOS: Record<Plano, string> = { free: 'Free', basico: 'Básico', pro: 'Pro' }

const cfg = ref<Cobranca | null>(null)
const form = reactive({
  precos: { free: '0,00', basico: '0,00', pro: '0,00' } as Record<Plano, string>,
  dia_vencimento: 10,
  tolerancia_dias: 7,
  modo: 'desligado' as Cobranca['pix']['modo'],
  psp: 'efi' as Cobranca['pix']['psp'],
  chave: '',
  nome_recebedor: '',
  cidade: '',
  client_id: '',
  client_secret: '',
  certificado: '',
  certificado_nome: '',
  senha_certificado: '',
  sandbox: false,
})
const faturas = ref<Fatura[]>([])
const filtro = ref<'aberta' | 'paga' | ''>('aberta')
const msg = ref('')
const erro = ref('')
const ocupado = ref(false)

const totalAberto = computed(() =>
  faturas.value.filter((f) => f.status === 'aberta').reduce((s, f) => s + Number(f.valor), 0),
)

function mes(iso: string): string {
  const [ano, m] = iso.split('-')
  return `${m}/${ano}`
}
function data(iso: string): string {
  const [ano, m, d] = iso.split('-')
  return `${d}/${m}/${ano}`
}
function falha(e: unknown): void {
  erro.value = e instanceof ErroApi ? e.message : 'Algo deu errado. Tente novamente.'
}

function preencher(c: Cobranca): void {
  cfg.value = c
  for (const p of Object.keys(PLANOS) as Plano[]) form.precos[p] = paraTexto(c.precos[p])
  form.dia_vencimento = c.dia_vencimento
  form.tolerancia_dias = c.tolerancia_dias
  form.modo = c.pix.modo
  form.psp = c.pix.psp
  form.chave = c.pix.chave
  form.nome_recebedor = c.pix.nome_recebedor
  form.cidade = c.pix.cidade
  form.sandbox = c.pix.credenciais.sandbox === true
  form.client_id = form.client_secret = form.certificado = form.senha_certificado = ''
  form.certificado_nome = ''
}

async function carregarFaturas(): Promise<void> {
  const q = filtro.value ? `?status=${filtro.value}` : ''
  const lista = await api<Fatura[]>(`/plataforma/faturas${q}`)
  faturas.value = Array.isArray(lista) ? lista : []
}

async function carregar(): Promise<void> {
  try {
    const c = await api<Cobranca>('/plataforma/cobranca')
    if (c?.pix) preencher(c)
    await carregarFaturas()
  } catch (e) {
    falha(e)
  }
}

async function lerCertificado(ev: Event): Promise<void> {
  const arq = (ev.target as HTMLInputElement).files?.[0]
  if (!arq) return
  const bytes = new Uint8Array(await arq.arrayBuffer())
  let bin = ''
  for (const b of bytes) bin += String.fromCharCode(b)
  form.certificado = btoa(bin)
  form.certificado_nome = arq.name
}

async function salvar(): Promise<void> {
  erro.value = msg.value = ''
  const precos: Record<string, string> = {}
  for (const p of Object.keys(PLANOS) as Plano[]) {
    const v = paraDecimal(form.precos[p] || '0')
    if (v === null) return void (erro.value = `Preço do plano ${PLANOS[p]} inválido.`)
    precos[p] = v
  }
  const credenciais: Record<string, string | boolean> = { sandbox: form.sandbox }
  for (const k of ['client_id', 'client_secret', 'certificado', 'senha_certificado'] as const)
    if (form[k]) credenciais[k] = form[k]
  ocupado.value = true
  try {
    const c = await api<Cobranca>('/plataforma/cobranca', {
      method: 'PUT',
      json: {
        precos,
        dia_vencimento: form.dia_vencimento,
        tolerancia_dias: form.tolerancia_dias,
        pix: {
          modo: form.modo,
          psp: form.psp,
          chave: form.chave,
          nome_recebedor: form.nome_recebedor,
          cidade: form.cidade,
          credenciais,
        },
      },
    })
    preencher(c)
    msg.value = '✓ Cobrança salva.'
  } catch (e) {
    falha(e)
  } finally {
    ocupado.value = false
  }
}

async function testar(): Promise<void> {
  erro.value = msg.value = ''
  try {
    const r = await api<{ ok: boolean; mensagem: string }>('/plataforma/cobranca/testar', {
      method: 'POST',
    })
    if (r.ok) msg.value = `✓ ${r.mensagem}`
    else erro.value = r.mensagem
  } catch (e) {
    falha(e)
  }
}

async function acao(f: Fatura, qual: 'pagar' | 'cancelar'): Promise<void> {
  const texto =
    qual === 'pagar'
      ? `Confirmar que ${f.loja_nome} pagou ${formatarReais(f.valor)}?`
      : `Cancelar a fatura de ${mes(f.competencia)} de ${f.loja_nome}? Ela deixa de ser cobrada.`
  if (!window.confirm(texto)) return
  erro.value = msg.value = ''
  try {
    await api(`/plataforma/faturas/${f.id}/${qual}`, { method: 'POST' })
    await carregarFaturas()
    emit('mudou')
  } catch (e) {
    falha(e)
  }
}

async function gerarAgora(): Promise<void> {
  erro.value = msg.value = ''
  try {
    const r = await api<{ faturas: number; bloqueadas: number; liberadas: number }>(
      '/plataforma/faturas/gerar',
      { method: 'POST' },
    )
    msg.value = `✓ ${r.faturas} fatura(s) criada(s), ${r.bloqueadas} loja(s) bloqueada(s), ${r.liberadas} liberada(s).`
    await carregarFaturas()
    emit('mudou')
  } catch (e) {
    falha(e)
  }
}

onMounted(carregar)
</script>

<template>
  <section class="cobranca">
    <h2>Cobrança das lojas</h2>
    <p v-if="msg" class="ok" role="status">{{ msg }}</p>
    <p v-if="erro" class="erro" role="alert">{{ erro }}</p>

    <form v-if="cfg" class="config" @submit.prevent="salvar">
      <fieldset>
        <legend>Mensalidade por plano</legend>
        <div class="grade">
          <label v-for="(nome, p) in PLANOS" :key="p">
            {{ nome }} (R$)
            <input v-model="form.precos[p]" :name="`preco-${p}`" inputmode="decimal" />
          </label>
          <label>
            Dia do vencimento
            <input v-model.number="form.dia_vencimento" name="dia" type="number" min="1" max="28" />
          </label>
          <label>
            Tolerância (dias)
            <input
              v-model.number="form.tolerancia_dias"
              name="tolerancia"
              type="number"
              min="0"
              max="60"
            />
          </label>
        </div>
        <small>
          Plano com valor zero não gera fatura. O mês em que a loja é criada não é cobrado. Depois
          do vencimento mais a tolerância, os pedidos pelo QR da loja ficam bloqueados até o
          pagamento.
        </small>
      </fieldset>

      <fieldset>
        <legend>Pix da plataforma (onde as lojas pagam)</legend>
        <div class="grade">
          <label>
            Modo
            <select v-model="form.modo" name="modo">
              <option value="desligado">Desligado</option>
              <option value="estatico">Pix estático (você confirma à mão)</option>
              <option value="psp">Banco integrado (confirma sozinho)</option>
            </select>
          </label>
          <label v-if="form.modo === 'psp'">
            Banco (PSP)
            <select v-model="form.psp" name="psp">
              <option v-for="p in cfg.psps" :key="p.id" :value="p.id">{{ p.nome }}</option>
            </select>
          </label>
          <label v-if="form.modo !== 'desligado'">
            Chave Pix
            <input v-model="form.chave" name="chave" />
          </label>
          <template v-if="form.modo === 'estatico'">
            <label>Nome do recebedor <input v-model="form.nome_recebedor" name="nome" /></label>
            <label>Cidade <input v-model="form.cidade" name="cidade" /></label>
          </template>
          <template v-if="form.modo === 'psp' && form.psp === 'efi'">
            <label>
              Client ID
              <input
                v-model="form.client_id"
                name="client_id"
                autocomplete="off"
                :placeholder="cfg.pix.credenciais.client_id ? '•••••• (gravado)' : ''"
              />
            </label>
            <label>
              Client Secret
              <input
                v-model="form.client_secret"
                name="client_secret"
                type="password"
                autocomplete="off"
                :placeholder="cfg.pix.credenciais.client_secret ? '•••••• (gravado)' : ''"
              />
            </label>
            <label>
              Certificado (.p12)
              <input type="file" accept=".p12,.pfx" name="certificado" @change="lerCertificado" />
              <small v-if="form.certificado_nome">{{ form.certificado_nome }}</small>
              <small v-else-if="cfg.pix.credenciais.certificado">Já enviado.</small>
            </label>
            <label>
              Senha do certificado (se houver)
              <input
                v-model="form.senha_certificado"
                name="senha_certificado"
                type="password"
                autocomplete="off"
              />
            </label>
            <label class="marca">
              <input v-model="form.sandbox" type="checkbox" name="sandbox" /> Ambiente de
              homologação
            </label>
          </template>
        </div>
        <small v-if="cfg.pix.url_webhook">Webhook: {{ cfg.pix.url_webhook }}</small>
        <small v-if="form.modo === 'psp' && form.psp === 'efi'">
          Use uma chave Pix diferente das chaves das lojas: a Efí aceita um único webhook por chave.
        </small>
      </fieldset>

      <div class="acoes">
        <button type="submit" class="primario" :disabled="ocupado">Salvar cobrança</button>
        <button v-if="cfg.pix.modo !== 'desligado'" type="button" @click="testar">
          Testar Pix
        </button>
        <button type="button" @click="gerarAgora">Gerar faturas agora</button>
      </div>
    </form>

    <div class="faturas">
      <h3>Faturas</h3>
      <label>
        Mostrar
        <select v-model="filtro" name="filtro" @change="carregarFaturas">
          <option value="aberta">Em aberto</option>
          <option value="paga">Pagas</option>
          <option value="">Todas</option>
        </select>
      </label>
      <p v-if="filtro === 'aberta' && faturas.length" class="sub">
        Total em aberto: {{ formatarReais(totalAberto) }}
      </p>
      <table v-if="faturas.length">
        <thead>
          <tr>
            <th>Loja</th>
            <th>Mês</th>
            <th>Valor</th>
            <th>Vencimento</th>
            <th>Situação</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="f in faturas" :key="f.id">
            <td>
              {{ f.loja_nome }}<br /><small>{{ f.loja_slug }} · {{ PLANOS[f.plano] }}</small>
            </td>
            <td>{{ mes(f.competencia) }}</td>
            <td>{{ formatarReais(f.valor) }}</td>
            <td>{{ data(f.vencimento) }}</td>
            <td>
              <template v-if="f.status === 'paga'"
                >✓ Paga<small v-if="f.pago_manual"> (à mão)</small></template
              >
              <template v-else-if="f.status === 'cancelada'">Cancelada</template>
              <span v-else-if="f.vencida" class="vencida"
                >⚠ Vencida<template v-if="f.loja_bloqueada"> · QR bloqueado</template></span
              >
              <template v-else>Em aberto</template>
            </td>
            <td class="acoes-linha">
              <template v-if="f.status === 'aberta'">
                <button type="button" class="link" @click="acao(f, 'pagar')">marcar paga</button>
                <button type="button" class="link perigo" @click="acao(f, 'cancelar')">
                  cancelar
                </button>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="sub">Nenhuma fatura.</p>
    </div>
  </section>
</template>

<style scoped>
.cobranca {
  margin-top: 2rem;
  display: grid;
  gap: 1rem;
}
fieldset {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  display: grid;
  gap: 0.5rem;
}
.grade {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 0.75rem;
}
.grade input:not([type='checkbox']),
.grade select {
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
}
.faturas > label {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
}
label {
  display: grid;
  gap: 0.25rem;
}
.marca {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
small,
.sub {
  color: var(--cor-texto-suave);
}
.acoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-top: 0.5rem;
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
.acoes-linha {
  white-space: nowrap;
}
.link {
  background: none;
  border: none;
  color: var(--cor-primaria-escura, var(--cor-primaria));
  text-decoration: underline;
  min-height: var(--toque-min);
}
.perigo {
  color: var(--cor-erro);
}
.vencida {
  color: var(--cor-erro);
  font-weight: 600;
}
.ok {
  color: var(--cor-sucesso);
}
.erro {
  color: var(--cor-erro);
}
</style>
