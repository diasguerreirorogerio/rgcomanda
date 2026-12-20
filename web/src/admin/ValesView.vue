<script setup lang="ts">
/** Vale-presente: venda pelo link (Pix), venda no balcão, confirmação de Pix
 * estático, cancelamento e a lista dos vales. */
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarDataHora, formatarReais } from '@/shared/formato'
import { mensagem } from './integracoes/util'

interface Config {
  ativo: boolean
  valores: string[]
  valor_min: string
  valor_max: string
  validade_meses: number
  pix_ativo: boolean
  link: string
}
interface Vale {
  id: string
  codigo: string | null
  valor: string
  saldo: string
  status: 'pendente' | 'ativo' | 'cancelado' | 'expirado'
  origem: 'online' | 'balcao'
  comprador_nome: string
  presenteado_nome: string | null
  validade: string
  forma_pagamento: string | null
  psp: string | null
  criado_em: string
}

const STATUS: Record<Vale['status'], string> = {
  pendente: 'Esperando Pix',
  ativo: 'Ativo',
  cancelado: 'Cancelado',
  expirado: 'Vencido',
}

const cfg = ref<Config | null>(null)
const valoresTexto = ref('')
const vales = ref<Vale[]>([])
const filtro = ref('')
const erro = ref('')
const ok = ref('')
const venda = reactive({ valor: '', forma_pagamento: 'dinheiro', comprador_nome: '', presenteado_nome: '' })

const totalEmAberto = computed(() =>
  vales.value.filter((v) => v.status === 'ativo').reduce((s, v) => s + Number(v.saldo), 0),
)

async function carregar(): Promise<void> {
  try {
    cfg.value = await api<Config>('/admin/vales/config')
    valoresTexto.value = cfg.value.valores.map((v) => v.replace('.', ',')).join('; ')
    vales.value = await api<Vale[]>(`/admin/vales${filtro.value ? `?status=${filtro.value}` : ''}`)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function aviso(t: string): void {
  erro.value = ''
  ok.value = t
}

async function salvarConfig(): Promise<void> {
  if (!cfg.value) return
  try {
    const valores = valoresTexto.value
      .split(/[;\s]+/)
      .filter(Boolean)
      .map((v) => v.replace(',', '.'))
    cfg.value = await api<Config>('/admin/vales/config', {
      method: 'PUT',
      json: {
        ativo: cfg.value.ativo,
        valores,
        valor_min: cfg.value.valor_min,
        valor_max: cfg.value.valor_max,
        validade_meses: cfg.value.validade_meses,
      },
    })
    aviso('Vale-presente salvo.')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function vender(): Promise<void> {
  try {
    const v = await api<Vale>('/admin/vales', {
      method: 'POST',
      json: {
        valor: venda.valor.replace(',', '.'),
        forma_pagamento: venda.forma_pagamento,
        comprador_nome: venda.comprador_nome.trim(),
        presenteado_nome: venda.presenteado_nome.trim() || null,
      },
    })
    aviso(`Vale ${v.codigo} de ${formatarReais(v.valor)} vendido. Entregue o código ao cliente.`)
    Object.assign(venda, { valor: '', comprador_nome: '', presenteado_nome: '' })
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function confirmar(v: Vale): Promise<void> {
  if (!window.confirm(`O Pix de ${formatarReais(v.valor)} de ${v.comprador_nome} entrou na conta?`)) return
  try {
    await api(`/admin/vales/${v.id}/confirmar`, { method: 'POST' })
    aviso('Vale ativado.')
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function cancelar(v: Vale): Promise<void> {
  const motivo = window.prompt('Motivo do cancelamento:')
  if (!motivo) return
  try {
    await api(`/admin/vales/${v.id}/cancelar`, { method: 'POST', json: { motivo } })
    aviso('Vale cancelado.')
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
}

onMounted(carregar)
</script>

<template>
  <div class="admin-cartoes">
    <h2>Vale-presente</h2>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>

    <section v-if="cfg" class="cartao" aria-labelledby="t-vcfg">
      <h3 id="t-vcfg">Venda pelo link</h3>
      <p v-if="!cfg.pix_ativo" class="dica">Ligue o Pix em Configurações para vender pelo link.</p>
      <form class="campos" @submit.prevent="salvarConfig">
        <label class="linha"><input v-model="cfg.ativo" type="checkbox" /> Vender vale-presente pelo link</label>
        <label>Valores sugeridos (separe com ;) <input v-model="valoresTexto" placeholder="50; 100; 150" /></label>
        <label>Valor mínimo <input v-model="cfg.valor_min" inputmode="decimal" /></label>
        <label>Valor máximo <input v-model="cfg.valor_max" inputmode="decimal" /></label>
        <label>Validade (meses) <input v-model.number="cfg.validade_meses" type="number" min="1" max="60" /></label>
        <button type="submit" class="primario">Salvar</button>
      </form>
      <p>Link: <a :href="cfg.link" target="_blank" rel="noopener">{{ cfg.link }}</a></p>
    </section>

    <section class="cartao" aria-labelledby="t-vbal">
      <h3 id="t-vbal">Vender no balcão</h3>
      <p class="dica">Em dinheiro, o valor entra na gaveta do seu caixa aberto.</p>
      <form class="campos" @submit.prevent="vender">
        <label>Valor <input v-model="venda.valor" inputmode="decimal" required /></label>
        <label>
          Pago com
          <select v-model="venda.forma_pagamento">
            <option value="dinheiro">Dinheiro</option>
            <option value="pix_balcao">Pix no balcão</option>
            <option value="credito">Crédito</option>
            <option value="debito">Débito</option>
            <option value="outro">Outro</option>
          </select>
        </label>
        <label>Quem compra <input v-model="venda.comprador_nome" maxlength="60" required /></label>
        <label>Para quem (opcional) <input v-model="venda.presenteado_nome" maxlength="60" /></label>
        <button type="submit" class="primario">Vender vale</button>
      </form>
    </section>

    <section class="cartao" aria-labelledby="t-vlista">
      <h3 id="t-vlista">Vales</h3>
      <p class="dica">Saldo em aberto nos vales ativos: {{ formatarReais(totalEmAberto) }}</p>
      <label>
        Mostrar
        <select v-model="filtro" @change="carregar">
          <option value="">Todos</option>
          <option value="pendente">Esperando Pix</option>
          <option value="ativo">Ativos</option>
          <option value="expirado">Vencidos</option>
          <option value="cancelado">Cancelados</option>
        </select>
      </label>
      <table class="tabela">
        <thead>
          <tr><th>Código</th><th>Quem comprou</th><th>Valor</th><th>Saldo</th><th>Situação</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="v in vales" :key="v.id">
            <td>{{ v.codigo ?? '—' }}</td>
            <td>
              {{ v.comprador_nome }}<template v-if="v.presenteado_nome"> → {{ v.presenteado_nome }}</template>
              <small> {{ formatarDataHora(v.criado_em) }}</small>
            </td>
            <td>{{ formatarReais(v.valor) }}</td>
            <td>{{ formatarReais(v.saldo) }}</td>
            <td>{{ STATUS[v.status] }}</td>
            <td>
              <button v-if="v.status === 'pendente' && v.psp === 'estatico'" type="button" @click="confirmar(v)">Confirmar Pix</button>
              <button v-if="v.status !== 'cancelado'" type="button" class="link" @click="cancelar(v)">Cancelar</button>
            </td>
          </tr>
        </tbody>
      </table>
    </section>
  </div>
</template>
