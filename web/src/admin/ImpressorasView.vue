<script setup lang="ts">
/**
 * Impressão térmica direta: cada impressora tem um token usado pelo programa
 * de impressão (agente) no computador da loja. O token aparece uma vez só.
 */
import { computed, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { formatarDataHora } from '@/shared/formato'
import { copiarTexto } from '@/shared/pix/pix'

interface Impressora {
  id: string
  nome: string
  setores: string[]
  colunas: number
  ativo: boolean
  ultimo_contato_em: string | null
  agente: Record<string, string> | null
  token?: string
}

const SETORES: Record<string, string> = {
  cozinha: 'Cozinha',
  chapa: 'Chapa',
  bar: 'Bar',
  balcao: 'Balcão',
}
const PAPEL: Record<number, string> = { 48: '80 mm', 42: '80 mm (fonte maior)', 32: '58 mm' }

const lista = ref<Impressora[]>([])
const erro = ref('')
const ocupado = ref(false)
const nova = ref({ nome: '', setores: [] as string[], colunas: 48 })
const tokenNovo = ref<{ nome: string; token: string } | null>(null)
const copiado = ref(false)

const endereco = computed(() => window.location.origin)
const comando = computed(() =>
  tokenNovo.value
    ? `python rgcomanda_impressora.py --url ${endereco.value} --token ${tokenNovo.value.token} --tcp IP_DA_IMPRESSORA:9100`
    : '',
)

function msg(e: unknown): string {
  return e instanceof ErroApi ? e.message : 'Não foi possível concluir.'
}

function online(i: Impressora): boolean {
  return !!i.ultimo_contato_em && Date.now() - new Date(i.ultimo_contato_em).getTime() < 60_000
}

async function carregar(): Promise<void> {
  try {
    lista.value = await api<Impressora[]>('/admin/impressoras')
  } catch (e) {
    erro.value = msg(e)
  }
}

async function criar(): Promise<void> {
  if (nova.value.nome.trim().length < 2) {
    erro.value = 'Dê um nome para a impressora (ex.: Cozinha).'
    return
  }
  ocupado.value = true
  erro.value = ''
  try {
    const r = await api<Impressora>('/admin/impressoras', { method: 'POST', json: nova.value })
    tokenNovo.value = { nome: r.nome, token: r.token! }
    nova.value = { nome: '', setores: [], colunas: 48 }
    await carregar()
  } catch (e) {
    erro.value = msg(e)
  } finally {
    ocupado.value = false
  }
}

async function alterar(i: Impressora, campos: Partial<Impressora>): Promise<void> {
  try {
    Object.assign(
      i,
      await api<Impressora>(`/admin/impressoras/${i.id}`, { method: 'PATCH', json: campos }),
    )
  } catch (e) {
    erro.value = msg(e)
  }
}

function alternarSetor(i: Impressora, s: string): void {
  const setores = i.setores.includes(s) ? i.setores.filter((x) => x !== s) : [...i.setores, s]
  void alterar(i, { setores })
}

async function novoToken(i: Impressora): Promise<void> {
  if (
    !window.confirm(
      `Gerar outro token para ${i.nome}? O programa atual para de imprimir até receber o novo.`,
    )
  )
    return
  try {
    const r = await api<Impressora>(`/admin/impressoras/${i.id}/token`, { method: 'POST' })
    tokenNovo.value = { nome: r.nome, token: r.token! }
  } catch (e) {
    erro.value = msg(e)
  }
}

async function excluir(i: Impressora): Promise<void> {
  if (!window.confirm(`Excluir ${i.nome}?`)) return
  try {
    await api(`/admin/impressoras/${i.id}`, { method: 'DELETE' })
    lista.value = lista.value.filter((x) => x.id !== i.id)
  } catch (e) {
    erro.value = msg(e)
  }
}

async function copiar(): Promise<void> {
  copiado.value = await copiarTexto(comando.value)
  setTimeout(() => (copiado.value = false), 2000)
}

onMounted(carregar)
</script>

<template>
  <section class="impressoras">
    <h2>Impressoras térmicas</h2>
    <p class="dica">
      Imprime os pedidos direto na impressora térmica (ESC/POS), sem abrir a janela do navegador. Um
      programa pequeno roda no computador da loja, ligado à impressora. Veja o passo a passo no guia
      de instalação (docs/deploy.md, “Impressão térmica direta”).
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

    <div v-if="tokenNovo" class="token" role="status">
      <p>
        <strong>Token de {{ tokenNovo.nome }}</strong
        >: copie agora, ele não aparece de novo.
      </p>
      <code>{{ tokenNovo.token }}</code>
      <p>Comando para o computador da loja:</p>
      <code>{{ comando }}</code>
      <div class="acoes">
        <button type="button" @click="copiar">
          {{ copiado ? '✓ Copiado' : 'Copiar comando' }}
        </button>
        <button type="button" @click="tokenNovo = null">Já copiei</button>
      </div>
    </div>

    <form class="nova" @submit.prevent="criar">
      <label>
        Nome
        <input v-model="nova.nome" maxlength="60" placeholder="Ex.: Cozinha" />
      </label>
      <fieldset>
        <legend>Setores (nenhum marcado = todos)</legend>
        <label v-for="(n, s) in SETORES" :key="s" class="marca">
          <input v-model="nova.setores" type="checkbox" :value="s" />
          {{ n }}
        </label>
      </fieldset>
      <label>
        Papel
        <select v-model.number="nova.colunas">
          <option v-for="(n, c) in PAPEL" :key="c" :value="Number(c)">{{ n }}</option>
        </select>
      </label>
      <button class="primario" type="submit" :disabled="ocupado">Adicionar impressora</button>
    </form>

    <p v-if="!lista.length" class="dica">Nenhuma impressora cadastrada.</p>
    <ul class="lista">
      <li v-for="i in lista" :key="i.id" :class="{ inativa: !i.ativo }">
        <div class="cabeca">
          <strong>{{ i.nome }}</strong>
          <span class="estado" :class="{ on: online(i) }">
            {{
              !i.ativo
                ? 'Desativada'
                : online(i)
                  ? '● Conectada'
                  : i.ultimo_contato_em
                    ? `Último contato ${formatarDataHora(i.ultimo_contato_em)}`
                    : 'Aguardando o programa'
            }}
          </span>
        </div>
        <div class="setores">
          <label v-for="(n, s) in SETORES" :key="s" class="marca">
            <input type="checkbox" :checked="i.setores.includes(s)" @change="alternarSetor(i, s)" />
            {{ n }}
          </label>
          <small>{{ i.setores.length ? '' : '(todos os setores)' }} · {{ PAPEL[i.colunas] }}</small>
        </div>
        <div class="acoes">
          <button type="button" @click="alterar(i, { ativo: !i.ativo })">
            {{ i.ativo ? 'Desativar' : 'Ativar' }}
          </button>
          <button type="button" @click="novoToken(i)">Gerar outro token</button>
          <button type="button" @click="excluir(i)">Excluir</button>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.marca {
  flex-direction: row;
  align-items: center;
  gap: 0.375rem;
  min-height: var(--toque-min, 44px);
}
.nova {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  align-items: end;
  margin: 1rem 0;
}
fieldset {
  display: flex;
  gap: 0.75rem;
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
}
.token {
  background: var(--cor-sucesso-fundo);
  border: 1px solid var(--cor-sucesso);
  border-radius: var(--raio);
  padding: 0.75rem 1rem;
  margin: 1rem 0;
}
.token code {
  display: block;
  word-break: break-all;
  background: var(--cor-fundo);
  padding: 0.5rem;
  border-radius: 4px;
  margin: 0.25rem 0 0.5rem;
}
.lista {
  list-style: none;
  padding: 0;
}
.lista li {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.75rem 1rem;
  margin-bottom: 0.75rem;
}
.lista li.inativa {
  opacity: 0.7;
}
.cabeca {
  display: flex;
  justify-content: space-between;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.estado {
  color: var(--cor-texto-suave);
}
.estado.on {
  color: var(--cor-sucesso);
  font-weight: 600;
}
.setores {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  align-items: center;
}
.acoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.dica {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
}
</style>
