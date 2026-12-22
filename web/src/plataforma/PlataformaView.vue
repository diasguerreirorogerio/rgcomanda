<script setup lang="ts">
/** Plataforma (superadmin): lojas, planos, uso e onboarding de loja nova. */
import { computed, onMounted, reactive, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import AreaInterna from '@/shared/components/AreaInterna.vue'
import { formatarDataHora } from '@/shared/formato'
import CobrancaPainel from './CobrancaPainel.vue'
import { gerarSlug } from './slug'

type Plano = 'free' | 'basico' | 'pro'
interface Loja {
  id: string
  nome: string
  slug: string
  cnpj: string | null
  telefone: string | null
  endereco: string | null
  plano: Plano
  ativo: boolean
  bloqueada?: boolean
  criado_em: string
  dono: { nome: string; email: string } | null
  uso: { pedidos_mes: number; pedidos_mes_anterior: number; usuarios: number; pontos: number }
}

const PLANOS: Record<Plano, string> = { free: 'Free', basico: 'Básico', pro: 'Pro' }

const lojas = ref<Loja[]>([])
const erro = ref('')
const ok = ref('')
const ocupado = ref(false)
const busca = ref('')
const criando = ref(false)
const nova = reactive({
  nome: '',
  slug: '',
  plano: 'free' as Plano,
  telefone: '',
  dono_nome: '',
  dono_email: '',
  dono_senha: '',
  mesas: 10,
  balcao: true,
  cardapio_exemplo: true,
})
const slugEditado = ref(false)

const filtradas = computed(() => {
  const q = busca.value.trim().toLowerCase()
  return q
    ? lojas.value.filter((l) => `${l.nome} ${l.slug} ${l.dono?.email ?? ''}`.toLowerCase().includes(q))
    : lojas.value
})
const totalPedidos = computed(() => lojas.value.reduce((s, l) => s + l.uso.pedidos_mes, 0))

function aoDigitarNome(): void {
  if (!slugEditado.value) nova.slug = gerarSlug(nova.nome)
}

function mensagem(e: unknown): string {
  if (e instanceof ErroApi) {
    const campos = (e.detalhes?.campos ?? []) as { campo: string; mensagem: string }[]
    if (campos.length) return campos.map((c) => `${c.campo.split('.').pop()}: ${c.mensagem}`).join('; ')
    return e.message
  }
  return 'Algo deu errado. Tente novamente.'
}

async function carregar(): Promise<void> {
  try {
    lojas.value = await api<Loja[]>('/plataforma/lojas')
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function criar(): Promise<void> {
  erro.value = ''
  ok.value = ''
  ocupado.value = true
  try {
    const l = await api<Loja>('/plataforma/lojas', {
      method: 'POST',
      json: { ...nova, telefone: nova.telefone || null },
    })
    lojas.value = [...lojas.value, l].sort((a, b) => a.nome.localeCompare(b.nome))
    ok.value = `Loja "${l.nome}" criada. O dono entra com a loja "${l.slug}" e o e-mail ${l.dono?.email}.`
    Object.assign(nova, { nome: '', slug: '', telefone: '', dono_nome: '', dono_email: '', dono_senha: '' })
    slugEditado.value = false
    criando.value = false
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    ocupado.value = false
  }
}

type Editavel = Pick<Loja, 'nome' | 'cnpj' | 'telefone' | 'endereco'>
const editando = ref<string | null>(null)
const edicao = reactive<Editavel>({ nome: '', cnpj: '', telefone: '', endereco: '' })

function editar(l: Loja): void {
  editando.value = l.id
  Object.assign(edicao, { nome: l.nome, cnpj: l.cnpj ?? '', telefone: l.telefone ?? '', endereco: l.endereco ?? '' })
}

async function salvarEdicao(l: Loja): Promise<void> {
  if (await alterar(l, { ...edicao })) {
    editando.value = null
    ok.value = `Dados de "${edicao.nome}" salvos.`
  }
}

async function alterar(l: Loja, dados: Partial<Pick<Loja, 'plano' | 'ativo'> & Editavel>): Promise<boolean> {
  if (dados.ativo === false && !confirm(`Suspender "${l.nome}"? Ninguém da loja entra e os QR Codes param.`)) return false
  erro.value = ''
  ok.value = ''
  try {
    const nova = await api<Loja>(`/plataforma/lojas/${l.id}`, { method: 'PATCH', json: dados })
    lojas.value = lojas.value.map((x) => (x.id === l.id ? nova : x))
    return true
  } catch (e) {
    erro.value = mensagem(e)
    return false
  }
}

onMounted(carregar)
</script>

<template>
  <AreaInterna titulo="Plataforma" cartao>
    <div class="topo">
      <div>
        <h2>Lojas</h2>
        <p class="sub">
          {{ lojas.length }} {{ lojas.length === 1 ? 'loja' : 'lojas' }} ·
          {{ totalPedidos }} pedidos este mês
        </p>
      </div>
      <button v-if="!criando" type="button" class="primario" @click="criando = true">+ Nova loja</button>
    </div>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="ok" class="ok" role="status">✓ {{ ok }}</p>

    <form v-if="criando" class="nova" @submit.prevent="criar">
      <h3>Nova loja</h3>
      <div class="grade">
        <label>Nome da loja <input v-model="nova.nome" name="nome" required minlength="2" @input="aoDigitarNome" /></label>
        <label>
          Endereço de acesso (slug)
          <input v-model="nova.slug" name="slug" required pattern="[a-z0-9]+(-[a-z0-9]+)*" @input="slugEditado = true" />
          <small>Usado no login da equipe.</small>
        </label>
        <label>
          Plano
          <select v-model="nova.plano" name="plano">
            <option v-for="(n, p) in PLANOS" :key="p" :value="p">{{ n }}</option>
          </select>
        </label>
        <label>Telefone <input v-model="nova.telefone" name="telefone" /></label>
      </div>
      <h4>Dono da loja</h4>
      <div class="grade">
        <label>Nome <input v-model="nova.dono_nome" name="dono_nome" required minlength="2" /></label>
        <label>E-mail <input v-model="nova.dono_email" name="dono_email" type="email" required /></label>
        <label>
          Senha inicial
          <input v-model="nova.dono_senha" name="dono_senha" type="text" required minlength="8" autocomplete="off" />
          <small>Mínimo 8 caracteres. Passe ao dono por um canal seguro.</small>
        </label>
      </div>
      <h4>Começar com</h4>
      <div class="grade">
        <label>Mesas <input v-model.number="nova.mesas" name="mesas" type="number" min="0" max="200" /></label>
        <label class="marca"><input v-model="nova.balcao" type="checkbox" /> Balcão</label>
        <label class="marca"><input v-model="nova.cardapio_exemplo" type="checkbox" /> Cardápio de exemplo</label>
      </div>
      <div class="acoes">
        <button type="submit" class="primario" :disabled="ocupado">Criar loja</button>
        <button type="button" @click="criando = false">Cancelar</button>
      </div>
    </form>

    <input v-if="lojas.length > 5" v-model="busca" type="search" class="busca" placeholder="Buscar loja" aria-label="Buscar loja" />

    <table class="lojas">
      <thead>
        <tr>
          <th>Loja</th>
          <th>Dono</th>
          <th>Plano</th>
          <th class="num">Pedidos no mês</th>
          <th class="num">Mês anterior</th>
          <th>Situação</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="l in filtradas" :key="l.id" :class="{ suspensa: !l.ativo }">
          <td>
            <form v-if="editando === l.id" class="edicao" @submit.prevent="salvarEdicao(l)">
              <label>Nome <input v-model="edicao.nome" name="edit-nome" required minlength="2" maxlength="120" /></label>
              <label>CNPJ <input v-model="edicao.cnpj" name="edit-cnpj" maxlength="18" inputmode="numeric" /></label>
              <label>Telefone <input v-model="edicao.telefone" name="edit-telefone" maxlength="20" inputmode="tel" /></label>
              <label>Endereço <input v-model="edicao.endereco" name="edit-endereco" maxlength="255" /></label>
              <div class="acoes">
                <button type="submit" class="primario">Salvar</button>
                <button type="button" @click="editando = null">Cancelar</button>
              </div>
            </form>
            <template v-else>
              <strong>{{ l.nome }}</strong>
              <button type="button" class="link" :aria-label="`Editar dados de ${l.nome}`" @click="editar(l)">editar</button><br />
              <small>{{ l.slug }} · desde {{ formatarDataHora(l.criado_em).slice(0, 10) }} · {{ l.uso.pontos }} pontos · {{ l.uso.usuarios }} usuários</small>
              <small v-if="l.telefone || l.endereco || l.cnpj" class="contato"><br />{{ [l.cnpj, l.telefone, l.endereco].filter(Boolean).join(' · ') }}</small>
            </template>
          </td>
          <td>
            <template v-if="l.dono">{{ l.dono.nome }}<br /><small>{{ l.dono.email }}</small></template>
            <small v-else>—</small>
          </td>
          <td>
            <select :value="l.plano" :aria-label="`Plano de ${l.nome}`" @change="alterar(l, { plano: ($event.target as HTMLSelectElement).value as Plano })">
              <option v-for="(n, p) in PLANOS" :key="p" :value="p">{{ n }}</option>
            </select>
          </td>
          <td class="num">{{ l.uso.pedidos_mes }}</td>
          <td class="num">{{ l.uso.pedidos_mes_anterior }}</td>
          <td>
            <span class="status">{{ l.ativo ? '● Ativa' : '⏸ Suspensa' }}</span>
            <span v-if="l.bloqueada" class="bloqueada"><br />⚠ Mensalidade atrasada: QR bloqueado</span>
            <button v-if="l.ativo" type="button" class="link perigo" @click="alterar(l, { ativo: false })">suspender</button>
            <button v-else type="button" class="link" @click="alterar(l, { ativo: true })">reativar</button>
          </td>
        </tr>
      </tbody>
    </table>
    <p v-if="!lojas.length" class="vazio">Nenhuma loja ainda. Crie a primeira.</p>

    <CobrancaPainel @mudou="carregar" />
  </AreaInterna>
</template>

<style scoped>
.bloqueada {
  color: var(--cor-erro);
  font-size: 0.875rem;
}
.topo {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
}
.sub,
small {
  color: var(--cor-texto-suave);
}
.nova {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 1rem;
  margin: 1rem 0;
}
.nova h3,
.nova h4 {
  margin: 0.25rem 0 0.5rem;
}
.grade {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 0.75rem;
  align-items: end;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.marca {
  flex-direction: row;
  align-items: center;
  min-height: var(--toque-min);
}
.acoes {
  display: flex;
  gap: 0.75rem;
  margin-top: 1rem;
}
.busca {
  margin: 1rem 0 0.5rem;
  width: 100%;
  max-width: 360px;
}
.edicao {
  display: grid;
  gap: 0.4rem;
  min-width: 16rem;
}
.edicao label {
  display: grid;
  font-size: 0.85rem;
}
.edicao .acoes {
  display: flex;
  gap: 0.5rem;
}
.lojas {
  width: 100%;
  border-collapse: collapse;
  margin-top: 1rem;
}
th,
td {
  text-align: left;
  padding: 0.5rem 0.25rem;
  border-bottom: 1px solid var(--cor-borda);
  vertical-align: top;
}
.num {
  text-align: right;
}
.suspensa {
  opacity: 0.6;
}
.status {
  margin-right: 0.5rem;
}
.erro {
  color: var(--cor-erro);
}
.ok {
  color: var(--cor-sucesso);
}
.vazio {
  color: var(--cor-texto-suave);
}
</style>
