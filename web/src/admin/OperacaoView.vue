<script setup lang="ts">
/** Reservas pelo link da loja, lista de espera e cadastro dos entregadores. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import { mensagem } from './integracoes/util'
import FilaCard from './integracoes/FilaCard.vue'

interface ConfigReservas {
  ativo: boolean
  confirmacao: 'manual' | 'automatica'
  antecedencia_min: number
  dias_max: number
  max_pessoas: number
  duracao_min: number
  aviso_min: number
  tolerancia_min: number
  link?: string
}
interface Entregador {
  id: string
  nome: string
  telefone: string | null
  taxa_padrao: string | null
  ativo: boolean
}

const reservas = ref<ConfigReservas | null>(null)
const entregadores = ref<Entregador[]>([])
const novo = ref({ nome: '', telefone: '', taxa_padrao: '' })
const editando = ref<Entregador | null>(null)
const erro = ref('')
const ok = ref('')

async function carregar(): Promise<void> {
  try {
    reservas.value = await api<ConfigReservas>('/admin/reservas/config')
    entregadores.value = await api<Entregador[]>('/admin/entregadores')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function avisar(texto: string): void {
  erro.value = ''
  ok.value = texto
}

async function salvarReservas(): Promise<void> {
  if (!reservas.value) return
  try {
    const { link: _l, ...corpo } = reservas.value
    reservas.value = await api<ConfigReservas>('/admin/reservas/config', {
      method: 'PUT',
      json: corpo,
    })
    avisar('Reservas salvas.')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

function corpoEntregador(e: { nome: string; telefone: string | null; taxa_padrao: string | null; ativo?: boolean }) {
  const taxa = String(e.taxa_padrao ?? '').replace(',', '.').trim()
  return {
    nome: e.nome.trim(),
    telefone: e.telefone?.trim() || null,
    taxa_padrao: taxa || null,
    ativo: e.ativo ?? true,
  }
}

async function criarEntregador(): Promise<void> {
  try {
    await api('/admin/entregadores', { method: 'POST', json: corpoEntregador(novo.value) })
    novo.value = { nome: '', telefone: '', taxa_padrao: '' }
    entregadores.value = await api<Entregador[]>('/admin/entregadores')
    avisar('Entregador cadastrado.')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function salvarEntregador(): Promise<void> {
  const e = editando.value
  if (!e) return
  try {
    await api(`/admin/entregadores/${e.id}`, { method: 'PUT', json: corpoEntregador(e) })
    editando.value = null
    entregadores.value = await api<Entregador[]>('/admin/entregadores')
    avisar('Entregador salvo.')
  } catch (err) {
    erro.value = mensagem(err)
  }
}

onMounted(carregar)
</script>

<template>
  <div class="admin-cartoes">
    <h2>Reservas, fila e entregas</h2>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>

    <section v-if="reservas" class="cartao" aria-labelledby="t-res">
      <h3 id="t-res">Reserva de mesa pelo link</h3>
      <p class="dica">
        O cliente reserva pelo link e a mesa aparece como reservada para o atendente perto do
        horário.
      </p>
      <form class="campos" @submit.prevent="salvarReservas">
        <label class="linha"><input v-model="reservas.ativo" type="checkbox" /> Receber reservas pelo link</label>
        <p v-if="reservas.ativo && reservas.link" class="dica">
          Link: <code class="token">{{ reservas.link }}</code>
        </p>
        <label>
          Confirmação
          <select v-model="reservas.confirmacao">
            <option value="manual">A equipe confirma cada reserva</option>
            <option value="automatica">Já entra confirmada</option>
          </select>
        </label>
        <label>Antecedência mínima (min) <input v-model.number="reservas.antecedencia_min" type="number" min="0" /></label>
        <label>Reservar com até (dias) <input v-model.number="reservas.dias_max" type="number" min="1" max="180" /></label>
        <label>Máximo de pessoas <input v-model.number="reservas.max_pessoas" type="number" min="1" max="99" /></label>
        <label>Duração da reserva (min) <input v-model.number="reservas.duracao_min" type="number" min="15" max="600" /></label>
        <label>Mostrar a mesa como reservada antes (min) <input v-model.number="reservas.aviso_min" type="number" min="0" /></label>
        <label>Tolerância de atraso (min) <input v-model.number="reservas.tolerancia_min" type="number" min="0" max="180" /></label>
        <button type="submit" class="primario">Salvar</button>
      </form>
    </section>

    <FilaCard />

    <section class="cartao" aria-labelledby="t-ent">
      <h3 id="t-ent">Entregadores</h3>
      <p class="dica">
        O caixa passa cada entrega para um entregador. A taxa padrão vale quando ele recebe um valor
        fixo; sem ela, usa a taxa de entrega cobrada do cliente.
      </p>
      <table v-if="entregadores.length" class="tabela">
        <tbody>
          <tr v-for="e in entregadores" :key="e.id">
            <template v-if="editando?.id === e.id">
              <td><input v-model="editando.nome" maxlength="60" aria-label="Nome" /></td>
              <td><input v-model="editando.telefone" maxlength="20" aria-label="Celular" /></td>
              <td><input v-model="editando.taxa_padrao" inputmode="decimal" aria-label="Taxa padrão" /></td>
              <td><label class="linha"><input v-model="editando.ativo" type="checkbox" /> ativo</label></td>
              <td>
                <button type="button" @click="salvarEntregador">Salvar</button>
                <button type="button" class="link" @click="editando = null">Cancelar</button>
              </td>
            </template>
            <template v-else>
              <td>{{ e.nome }}<small v-if="!e.ativo"> (inativo)</small></td>
              <td>{{ e.telefone ?? '' }}</td>
              <td>{{ e.taxa_padrao ? formatarReais(e.taxa_padrao) : 'taxa do pedido' }}</td>
              <td />
              <td><button type="button" class="link" @click="editando = { ...e }">Editar</button></td>
            </template>
          </tr>
        </tbody>
      </table>
      <form class="linha" @submit.prevent="criarEntregador">
        <input v-model="novo.nome" maxlength="60" placeholder="Nome" aria-label="Nome do entregador" />
        <input v-model="novo.telefone" maxlength="20" type="tel" placeholder="Celular" aria-label="Celular" />
        <input v-model="novo.taxa_padrao" inputmode="decimal" placeholder="Taxa fixa (opcional)" aria-label="Taxa fixa" />
        <button type="submit" :disabled="novo.nome.trim().length < 2">Cadastrar</button>
      </form>
    </section>
  </div>
</template>
