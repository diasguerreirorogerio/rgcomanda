<script setup lang="ts">
/**
 * Entregas do dia no caixa: passa o pedido de entrega para um entregador,
 * marca saída e entrega, e faz o acerto do dia com cada um.
 */
import { onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarHora, formatarReais } from '@/shared/formato'

interface SessaoEntrega {
  id: string
  aberta_em: string
  cliente: string | null
  telefone: string | null
  endereco: string | null
  bairro: string | null
  total: string
  taxa_entrega: string
}
interface Entrega {
  id: string
  status: 'atribuida' | 'saiu' | 'entregue' | 'cancelada'
  taxa: string
  criado_em: string
  acertada_em: string | null
  entregador: { id: string; nome: string }
  sessao: SessaoEntrega | null
  rastreio_url?: string | null
  entregador_url?: string | null
  posicao_em?: string | null
}
interface Painel {
  dia: string
  sem_entregador: SessaoEntrega[]
  entregas: Entrega[]
}
interface LinhaAcerto {
  entregador_id: string
  entregador: string
  entregas: number
  total: string
  a_acertar: string
  acertado: string
}
interface Entregador {
  id: string
  nome: string
  ativo: boolean
}

const aberto = ref(false)
const painel = ref<Painel | null>(null)
const acerto = ref<LinhaAcerto[]>([])
const entregadores = ref<Entregador[]>([])
const escolha = ref<Record<string, string>>({})
const erro = ref<string | null>(null)
const ok = ref<string | null>(null)

const STATUS: Record<Entrega['status'], string> = {
  atribuida: 'Aguardando saída',
  saiu: 'Saiu para entrega',
  entregue: 'Entregue',
  cancelada: 'Cancelada',
}

function falha(e: unknown): void {
  erro.value = e instanceof ErroApi ? e.message : 'Não foi possível concluir.'
}

async function carregar(): Promise<void> {
  try {
    const [p, a] = await Promise.all([
      api<Painel>('/caixa/entregas'),
      api<{ entregadores: LinhaAcerto[] }>('/caixa/entregas/acerto'),
    ])
    painel.value = p
    acerto.value = a.entregadores
    if (!entregadores.value.length) {
      try {
        entregadores.value = (await api<Entregador[]>('/admin/entregadores')).filter((x) => x.ativo)
      } catch {
        entregadores.value = []
      }
    }
    erro.value = null
  } catch (e) {
    falha(e)
  }
}

async function atribuir(sessaoId: string): Promise<void> {
  const entregadorId = escolha.value[sessaoId]
  if (!entregadorId) return
  try {
    await api('/caixa/entregas', { method: 'POST', json: { sessao_id: sessaoId, entregador_id: entregadorId } })
    ok.value = 'Entrega passada ao entregador.'
    await carregar()
  } catch (e) {
    falha(e)
  }
}

async function copiar(url: string, quem: 'entregador' | 'cliente'): Promise<void> {
  try {
    await navigator.clipboard.writeText(url)
    ok.value =
      quem === 'entregador'
        ? 'Link copiado. Mande para o entregador: ele vê o endereço e envia a posição.'
        : 'Link copiado. Mande para o cliente acompanhar a entrega.'
  } catch {
    window.prompt('Copie o link:', url)
  }
}

async function mudar(e: Entrega, status: 'saiu' | 'entregue' | 'cancelada'): Promise<void> {
  try {
    await api(`/caixa/entregas/${e.id}/status`, { method: 'POST', json: { status } })
    await carregar()
  } catch (err) {
    falha(err)
  }
}

async function acertar(l: LinhaAcerto): Promise<void> {
  if (!painel.value) return
  try {
    await api('/caixa/entregas/acerto', {
      method: 'POST',
      json: { entregador_id: l.entregador_id, dia: painel.value.dia },
    })
    ok.value = `Acerto de ${l.entregador} registrado: ${formatarReais(l.a_acertar)}.`
    await carregar()
  } catch (e) {
    falha(e)
  }
}

function alternar(): void {
  aberto.value = !aberto.value
  if (aberto.value) void carregar()
}

defineExpose({ carregar })
onMounted(() => {
  if (aberto.value) void carregar()
})
</script>

<template>
  <section class="entregas" aria-labelledby="t-entregas">
    <button type="button" class="titulo" :aria-expanded="aberto" @click="alternar">
      <h2 id="t-entregas">🛵 Entregas do dia</h2>
      <span aria-hidden="true">{{ aberto ? '▲' : '▼' }}</span>
    </button>
    <div v-if="aberto">
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
      <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>
      <template v-if="painel">
        <h3>Sem entregador</h3>
        <p v-if="!painel.sem_entregador.length" class="vazio">Nenhum pedido de entrega esperando.</p>
        <ul class="lista">
          <li v-for="s in painel.sem_entregador" :key="s.id">
            <span>
              <strong>{{ s.cliente || 'Cliente' }}</strong> · {{ s.endereco }}<template v-if="s.bairro">, {{ s.bairro }}</template>
              <small> desde {{ formatarHora(s.aberta_em) }} · {{ formatarReais(s.total) }}</small>
            </span>
            <span class="acoes">
              <select v-model="escolha[s.id]" :aria-label="`Entregador para ${s.cliente || 'o pedido'}`">
                <option value="">Entregador…</option>
                <option v-for="en in entregadores" :key="en.id" :value="en.id">{{ en.nome }}</option>
              </select>
              <button type="button" :disabled="!escolha[s.id]" @click="atribuir(s.id)">Passar</button>
            </span>
          </li>
        </ul>

        <h3>Em andamento e feitas</h3>
        <p v-if="!painel.entregas.length" class="vazio">Nenhuma entrega hoje.</p>
        <ul class="lista">
          <li v-for="e in painel.entregas" :key="e.id">
            <span>
              <strong>{{ e.entregador.nome }}</strong> · {{ e.sessao?.cliente || 'Cliente' }}
              <small> {{ STATUS[e.status] }} · taxa {{ formatarReais(e.taxa) }}</small>
              <small v-if="e.status === 'atribuida' || e.status === 'saiu'" class="links">
                <button v-if="e.entregador_url" type="button" class="link" @click="copiar(e.entregador_url, 'entregador')">
                  Copiar link do entregador
                </button>
                <button v-if="e.rastreio_url" type="button" class="link" @click="copiar(e.rastreio_url, 'cliente')">
                  Copiar link do cliente
                </button>
              </small>
            </span>
            <span class="acoes">
              <button v-if="e.status === 'atribuida'" type="button" @click="mudar(e, 'saiu')">Saiu</button>
              <button v-if="e.status === 'atribuida' || e.status === 'saiu'" type="button" @click="mudar(e, 'entregue')">
                Entregue
              </button>
              <button
                v-if="(e.status === 'atribuida' || e.status === 'saiu') && !e.acertada_em"
                type="button"
                class="link"
                @click="mudar(e, 'cancelada')"
              >
                Cancelar
              </button>
            </span>
          </li>
        </ul>

        <h3>Acerto do dia</h3>
        <p v-if="!acerto.length" class="vazio">Nada para acertar hoje.</p>
        <table v-else>
          <thead>
            <tr><th>Entregador</th><th>Entregas</th><th>Total</th><th>A acertar</th><th></th></tr>
          </thead>
          <tbody>
            <tr v-for="l in acerto" :key="l.entregador_id">
              <td>{{ l.entregador }}</td>
              <td>{{ l.entregas }}</td>
              <td>{{ formatarReais(l.total) }}</td>
              <td>{{ formatarReais(l.a_acertar) }}</td>
              <td>
                <button v-if="Number(l.a_acertar) > 0" type="button" @click="acertar(l)">Acertar</button>
                <span v-else>✓ Acertado</span>
              </td>
            </tr>
          </tbody>
        </table>
      </template>
    </div>
  </section>
</template>

<style scoped>
.entregas {
  margin: 0 0 1rem;
  background: var(--cor-fundo);
  border: 1px solid var(--cor-borda);
  border-radius: 8px;
  padding: 0.5rem 0.75rem;
}
.titulo {
  display: flex;
  width: 100%;
  justify-content: space-between;
  align-items: center;
  background: none;
  border: 0;
  padding: 0;
  min-height: var(--toque-min);
  color: var(--cor-texto);
  cursor: pointer;
}
h2 {
  font-size: 1.125rem;
  margin: 0;
}
h3 {
  font-size: 1rem;
  margin: 1rem 0 0.25rem;
}
.lista {
  list-style: none;
  padding: 0;
  margin: 0;
}
.lista li {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  justify-content: space-between;
  align-items: center;
  padding: 0.5rem 0;
  border-bottom: 1px solid var(--cor-borda);
}
.acoes {
  display: flex;
  gap: 0.5rem;
}
.acoes button,
.acoes select,
td button {
  min-height: var(--toque-min);
}
small {
  color: var(--cor-texto-suave);
}
table {
  width: 100%;
  border-collapse: collapse;
}
th,
td {
  text-align: left;
  padding: 0.25rem 0.5rem;
  border-bottom: 1px solid var(--cor-borda);
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.ok {
  color: var(--cor-sucesso);
}
.vazio {
  color: var(--cor-texto-suave);
}
.link {
  background: none;
  border: 0;
  text-decoration: underline;
  cursor: pointer;
}
</style>
