<script setup lang="ts">
/** Fiado: clientes, limites, dívida, extrato, ajuste e cobrança pelo WhatsApp. */
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '@/shared/api'
import { useAuth } from '@/shared/auth'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { formatarDataHora, formatarReais } from '@/shared/formato'
import type { ClienteFiado } from '@/caixa/caixa'
import { mensagem } from './integracoes/util'

interface Cliente extends ClienteFiado {
  telefone: string | null
  observacao: string | null
  ultima_compra_em: string | null
  ultimo_pagamento_em: string | null
}
interface Movimento {
  id: string
  tipo: 'compra' | 'estorno' | 'recebimento' | 'ajuste'
  valor: string
  saldo_apos: string
  metodo: string | null
  motivo: string | null
  por: string | null
  criado_em: string
}
const TIPOS: Record<Movimento['tipo'], string> = {
  compra: 'Compra',
  estorno: 'Compra estornada',
  recebimento: 'Pagamento',
  ajuste: 'Ajuste',
}

const auth = useAuth()
const clientes = ref<Cliente[]>([])
const aReceber = ref('0.00')
const carregado = ref(false)
const busca = ref('')
const erro = ref('')
const ok = ref('')
const editando = ref<string | null>(null)
const vazio = { nome: '', telefone: '', limite: '', observacao: '', ativo: true }
const form = reactive({ ...vazio })
const extratoDe = ref<string | null>(null)
const extrato = ref<Movimento[]>([])

const filtrados = computed(() => {
  const b = busca.value.trim().toLocaleLowerCase('pt-BR')
  return clientes.value.filter((c) => c.nome.toLocaleLowerCase('pt-BR').includes(b))
})

async function carregar(): Promise<void> {
  const r = await api<{ a_receber: string; clientes: Cliente[] }>('/admin/fiado')
  clientes.value = r.clientes
  aReceber.value = r.a_receber
  carregado.value = true
}

/** Faz, recarrega a lista e mostra o resultado. */
async function fazer(aviso: string, fn: () => Promise<unknown>): Promise<boolean> {
  erro.value = ok.value = ''
  try {
    await fn()
    await carregar()
    ok.value = aviso
    return true
  } catch (e) {
    erro.value = mensagem(e)
    return false
  }
}

function limpar(): void {
  editando.value = null
  Object.assign(form, vazio)
}

function editar(c: Cliente): void {
  editando.value = c.id
  Object.assign(form, {
    nome: c.nome,
    telefone: c.telefone ?? '',
    limite: c.limite === null ? '' : paraTexto(c.limite),
    observacao: c.observacao ?? '',
    ativo: c.ativo,
  })
}

async function salvar(): Promise<void> {
  const limite = form.limite.trim() ? paraDecimal(form.limite) : null
  if (form.limite.trim() && !limite) {
    erro.value = 'Limite inválido.'
    return
  }
  const id = editando.value
  const feito = await fazer(id ? 'Cliente salvo.' : 'Cliente cadastrado.', () =>
    api(id ? `/admin/fiado/${id}` : '/admin/fiado', {
      method: id ? 'PUT' : 'POST',
      json: { ...form, limite },
    }),
  )
  if (feito) limpar()
}

async function ajustar(c: Cliente): Promise<void> {
  const texto = window.prompt(`Quanto ${c.nome} deve de verdade?`, paraTexto(c.saldo))
  if (texto === null) return
  const saldo = paraDecimal(texto)
  if (!saldo) {
    erro.value = 'Valor inválido.'
    return
  }
  const motivo = window.prompt('Motivo do ajuste:')
  if (!motivo) return
  await fazer('Dívida ajustada.', () =>
    api(`/admin/fiado/${c.id}/ajuste`, { method: 'POST', json: { saldo, motivo } }),
  )
  if (extratoDe.value === c.id) await verExtrato(c, true)
}

async function excluir(c: Cliente): Promise<void> {
  if (!window.confirm(`Excluir ${c.nome}? O nome e o telefone serão apagados.`)) return
  await fazer('Cliente excluído.', () => api(`/admin/fiado/${c.id}`, { method: 'DELETE' }))
  if (editando.value === c.id) limpar()
}

async function verExtrato(c: Cliente, manter = false): Promise<void> {
  if (extratoDe.value === c.id && !manter) {
    extratoDe.value = null
    return
  }
  try {
    extrato.value = await api<Movimento[]>(`/admin/fiado/${c.id}/movimentos`)
    extratoDe.value = c.id
  } catch (e) {
    erro.value = mensagem(e)
  }
}

/** Abre a conversa com o texto pronto; quem envia é a pessoa. */
function linkCobranca(c: Cliente): string {
  const loja = auth.usuario?.loja?.nome ?? 'nossa loja'
  const texto = `Olá, ${c.nome.split(' ')[0]}! Sua conta em ${loja} está em ${formatarReais(c.saldo)}. Quando puder, passe para acertar. Obrigado!`
  return `https://wa.me/55${c.telefone}?text=${encodeURIComponent(texto)}`
}

onMounted(async () => {
  try {
    await carregar()
  } catch (e) {
    erro.value = mensagem(e)
  }
})
</script>

<template>
  <div class="admin-cartoes">
    <h2>Fiado</h2>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>

    <section class="cartao" aria-labelledby="t-fcad">
      <h3 id="t-fcad">{{ editando ? 'Editar cliente' : 'Novo cliente' }}</h3>
      <form class="campos" @submit.prevent="salvar">
        <label>Nome <input v-model="form.nome" name="nome" maxlength="80" required /></label>
        <label>Celular (opcional) <input v-model="form.telefone" name="telefone" type="tel" maxlength="20" /></label>
        <label>
          Limite (vazio = sem limite)
          <input v-model="form.limite" name="limite" inputmode="decimal" maxlength="12" placeholder="100,00" />
        </label>
        <label>Observação <input v-model="form.observacao" name="observacao" maxlength="200" /></label>
        <label class="linha"><input v-model="form.ativo" type="checkbox" name="ativo" /> Pode comprar fiado</label>
        <button type="submit" class="primario">{{ editando ? 'Salvar' : 'Cadastrar' }}</button>
        <button v-if="editando" type="button" @click="limpar">Cancelar</button>
      </form>
    </section>

    <section class="cartao" aria-labelledby="t-flista">
      <h3 id="t-flista">Clientes · {{ formatarReais(aReceber) }} a receber</h3>
      <p class="dica">Para receber, use o Caixa, em Receber fiado.</p>
      <input v-if="clientes.length > 5" v-model="busca" type="search" placeholder="Buscar" aria-label="Buscar cliente" />
      <p v-if="carregado && !clientes.length" class="dica">Nenhum cliente cadastrado.</p>
      <ul class="lista">
        <li v-for="c in filtrados" :key="c.id">
          <div>
            <strong>{{ c.nome }}</strong><span v-if="!c.ativo"> · 🔒 Bloqueado</span><br />
            Deve <strong>{{ formatarReais(c.saldo) }}</strong>
            · {{ c.limite === null ? 'sem limite' : `limite ${formatarReais(c.limite)}` }}
            <small v-if="c.ultimo_pagamento_em"><br />Último pagamento em {{ formatarDataHora(c.ultimo_pagamento_em) }}</small>
            <small v-else-if="Number(c.saldo) > 0"><br />Ainda não pagou nada</small>
            <small v-if="c.observacao"><br />{{ c.observacao }}</small>
          </div>
          <div class="acoes">
            <a v-if="c.telefone && Number(c.saldo) > 0" :href="linkCobranca(c)" target="_blank" rel="noopener">
              Cobrar no WhatsApp
            </a>
            <button type="button" :aria-expanded="extratoDe === c.id" @click="verExtrato(c)">Extrato</button>
            <button type="button" @click="editar(c)">Editar</button>
            <button type="button" @click="ajustar(c)">Ajustar dívida</button>
            <button v-if="Number(c.saldo) === 0" type="button" @click="excluir(c)">Excluir</button>
          </div>
          <div v-if="extratoDe === c.id" class="extrato">
            <p v-if="!extrato.length" class="dica">Nenhum lançamento.</p>
            <table v-else>
              <thead><tr><th>Quando</th><th>O quê</th><th class="num">Valor</th><th class="num">Dívida</th></tr></thead>
              <tbody>
                <tr v-for="m in extrato" :key="m.id">
                  <td>{{ formatarDataHora(m.criado_em) }}</td>
                  <td>
                    {{ TIPOS[m.tipo] }}<template v-if="m.metodo"> · {{ m.metodo }}</template
                    ><template v-if="m.motivo"> · {{ m.motivo }}</template
                    ><small v-if="m.por"> por {{ m.por }}</small>
                  </td>
                  <td class="num">{{ formatarReais(m.valor) }}</td>
                  <td class="num">{{ formatarReais(m.saldo_apos) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </li>
      </ul>
    </section>
  </div>
</template>

<style scoped>
.lista {
  list-style: none;
  margin: 0;
  padding: 0;
}
.lista li {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem 1rem;
  justify-content: space-between;
  align-items: center;
  padding: 0.75rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.acoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem;
  align-items: center;
}
.acoes button,
.acoes a {
  min-height: var(--toque-min);
}
.acoes a {
  display: inline-flex;
  align-items: center;
}
.extrato {
  flex-basis: 100%;
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
}
th,
td {
  text-align: left;
  padding: 0.375rem 0.5rem;
  border-bottom: 1px solid var(--cor-borda);
}
.num {
  text-align: right;
  white-space: nowrap;
}
</style>
