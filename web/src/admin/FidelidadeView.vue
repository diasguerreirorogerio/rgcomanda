<script setup lang="ts">
/** Programa de fidelidade com cashback: regras e clientes cadastrados. */
import { onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarDataHora, formatarReais } from '@/shared/formato'
import AniversarioCard from './AniversarioCard.vue'

interface Config {
  ativo: boolean
  pct: string
  validade_dias: number
  resgate_minimo: string
  indicacao_bonus?: string
}
interface Cliente {
  id: string
  telefone: string
  nome: string | null
  saldo: string
  consentido_em: string
  ultimo_credito_em: string | null
}

const cfg = ref<Config | null>(null)
const clientes = ref<Cliente[]>([])
const busca = ref('')
const erro = ref('')
const ok = ref('')
const salvando = ref(false)

function msg(e: unknown): string {
  return e instanceof ErroApi ? e.message : 'Não foi possível concluir.'
}
function decimal(v: string): string | null {
  const t = String(v).trim().replace(',', '.')
  return /^\d+(\.\d{1,2})?$/.test(t) ? Number(t).toFixed(2) : null
}
function telefone(t: string): string {
  return t.length === 11 ? `(${t.slice(0, 2)}) ${t.slice(2, 7)}-${t.slice(7)}` : t
}

async function carregarClientes(): Promise<void> {
  try {
    const q = busca.value.trim() ? `?busca=${encodeURIComponent(busca.value.trim())}` : ''
    clientes.value = await api<Cliente[]>(`/admin/fidelidade/clientes${q}`)
  } catch (e) {
    erro.value = msg(e)
  }
}

async function carregar(): Promise<void> {
  try {
    cfg.value = await api<Config>('/admin/fidelidade')
  } catch (e) {
    erro.value = msg(e)
  }
  await carregarClientes()
}

async function salvar(): Promise<void> {
  if (!cfg.value) return
  const pct = decimal(cfg.value.pct)
  const minimo = decimal(cfg.value.resgate_minimo)
  const bonus = decimal(cfg.value.indicacao_bonus ?? '0')
  if (pct === null || minimo === null || bonus === null) {
    erro.value = 'Confira a porcentagem, o mínimo e o bônus (ex.: 5 ou 2,5).'
    return
  }
  salvando.value = true
  erro.value = ''
  ok.value = ''
  try {
    cfg.value = await api<Config>('/admin/fidelidade', {
      method: 'PUT',
      json: { ...cfg.value, pct, resgate_minimo: minimo, indicacao_bonus: bonus },
    })
    ok.value = '✓ Programa de fidelidade salvo.'
  } catch (e) {
    erro.value = msg(e)
  } finally {
    salvando.value = false
  }
}

async function excluir(c: Cliente): Promise<void> {
  const aviso = Number(c.saldo) > 0 ? ` O saldo de ${formatarReais(c.saldo)} será perdido.` : ''
  if (!window.confirm(`Apagar o cadastro de ${telefone(c.telefone)}?${aviso}`)) return
  try {
    await api(`/admin/fidelidade/clientes/${c.id}`, { method: 'DELETE' })
    clientes.value = clientes.value.filter((x) => x.id !== c.id)
  } catch (e) {
    erro.value = msg(e)
  }
}

onMounted(carregar)
</script>

<template>
  <section class="fidelidade">
    <h2>Fidelidade</h2>
    <p class="dica">
      O cliente informa o celular (pelo QR ou no caixa) e ganha uma porcentagem do consumo quando a
      conta fecha. O saldo vira desconto no caixa na próxima visita. Taxa de serviço e de entrega
      não contam.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

    <form v-if="cfg" class="bloco" @submit.prevent="salvar">
      <label class="marca">
        <input v-model="cfg.ativo" type="checkbox" />
        <strong>Programa de cashback ligado</strong>
      </label>
      <div class="grade">
        <label>
          Cashback (% do consumo)
          <input v-model="cfg.pct" inputmode="decimal" />
        </label>
        <label>
          Saldo expira após (dias sem compra; 0 = nunca)
          <input v-model.number="cfg.validade_dias" type="number" min="0" max="730" />
        </label>
        <label>
          Saldo mínimo para usar (R$)
          <input v-model="cfg.resgate_minimo" inputmode="decimal" />
        </label>
        <label>
          Indique um amigo: bônus para quem indicou (R$; 0 = desligado)
          <input v-model="cfg.indicacao_bonus" inputmode="decimal" />
          <small>O cliente recebe um código; quando o amigo fecha a primeira conta, quem indicou ganha o bônus em cashback.</small>
        </label>
      </div>
      <div class="acoes">
        <button class="primario" type="submit" :disabled="salvando">
          {{ salvando ? 'Salvando…' : 'Salvar' }}
        </button>
        <span v-if="ok" class="ok" role="status">{{ ok }}</span>
      </div>
    </form>

    <AniversarioCard />

    <h3>Clientes</h3>
    <form class="busca" role="search" @submit.prevent="carregarClientes">
      <input
        v-model="busca"
        type="search"
        placeholder="Celular ou nome"
        aria-label="Buscar cliente"
      />
      <button type="submit">Buscar</button>
    </form>
    <p v-if="!clientes.length" class="dica">Nenhum cliente cadastrado.</p>
    <table v-else class="tabela">
      <thead>
        <tr>
          <th>Celular</th>
          <th>Nome</th>
          <th>Saldo</th>
          <th>Última compra</th>
          <th><span class="sr">Ações</span></th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="c in clientes" :key="c.id">
          <td>{{ telefone(c.telefone) }}</td>
          <td>{{ c.nome ?? '—' }}</td>
          <td>{{ formatarReais(c.saldo) }}</td>
          <td>{{ c.ultimo_credito_em ? formatarDataHora(c.ultimo_credito_em) : '—' }}</td>
          <td>
            <button type="button" @click="excluir(c)">Apagar cadastro</button>
          </td>
        </tr>
      </tbody>
    </table>
    <p class="dica">
      LGPD: apague o cadastro quando o cliente pedir. Celular e saldo saem do sistema.
    </p>
  </section>
</template>

<style scoped>
.bloco {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  max-width: 760px;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.marca {
  flex-direction: row;
  align-items: center;
  gap: 0.5rem;
  min-height: var(--toque-min, 44px);
}
.grade {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 0.75rem;
  align-items: end;
}
.busca {
  display: flex;
  gap: 0.5rem;
  margin: 0.5rem 0 1rem;
}
.tabela {
  width: 100%;
  border-collapse: collapse;
}
.tabela th,
.tabela td {
  text-align: left;
  padding: 0.5rem;
  border-bottom: 1px solid var(--cor-borda);
}
.acoes {
  display: flex;
  gap: 1rem;
  align-items: center;
}
.sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
.dica {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
}
.ok {
  color: var(--cor-sucesso);
}
</style>
