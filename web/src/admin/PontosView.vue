<script setup lang="ts">
/** Pontos de atendimento (mesas, balcão, totem) e impressão dos QR Codes. */
import { computed, onMounted, ref } from 'vue'
import { api, apiArquivo, ErroApi } from '@/shared/api'

interface Ponto {
  id: string
  tipo: 'mesa' | 'balcao' | 'totem'
  identificador: string
  qr_token: string
  ativo: boolean
  ambiente: string | null
  lugares?: number | null
  url: string
}

const TIPOS = { mesa: 'Mesa', balcao: 'Balcão', totem: 'Totem' } as const

const pontos = ref<Ponto[]>([])
const carregando = ref(true)
const erro = ref<string | null>(null)
const aviso = ref<string | null>(null)
const selecionados = ref<Set<string>>(new Set())

const lote = ref({ tipo: 'mesa' as Ponto['tipo'], prefixo: 'Mesa', inicio: 1, fim: 10, ambiente: '', lugares: '' as number | '' })
const novo = ref({ tipo: 'balcao' as Ponto['tipo'], identificador: '', ambiente: '', lugares: '' as number | '' })
const editando = ref<string | null>(null)
const nomeEdicao = ref('')

const ambientes = computed(() =>
  [...new Set(pontos.value.map((p) => p.ambiente).filter((a): a is string => !!a))].sort((a, b) =>
    a.localeCompare(b, 'pt-BR'),
  ),
)
const ativos = computed(() => pontos.value.filter((p) => p.ativo))

function falhou(e: unknown): void {
  erro.value = e instanceof ErroApi ? e.message : 'Algo deu errado. Tente de novo.'
}

async function carregar(): Promise<void> {
  carregando.value = true
  try {
    pontos.value = await api<Ponto[]>('/admin/pontos')
    erro.value = null
  } catch (e) {
    falhou(e)
  } finally {
    carregando.value = false
  }
}

async function criarLote(): Promise<void> {
  try {
    const criados = await api<Ponto[]>('/admin/pontos/lote', {
      method: 'POST',
      json: { ...lote.value, lugares: lote.value.lugares || null },
    })
    aviso.value = criados.length
      ? `${criados.length} ponto(s) criado(s).`
      : 'Esses pontos já existiam.'
    await carregar()
  } catch (e) {
    falhou(e)
  }
}

async function criarUm(): Promise<void> {
  if (!novo.value.identificador.trim()) return
  try {
    await api('/admin/pontos', { method: 'POST', json: { ...novo.value, lugares: novo.value.lugares || null } })
    novo.value.identificador = ''
    await carregar()
  } catch (e) {
    falhou(e)
  }
}

async function alterar(p: Ponto, dados: Partial<Ponto>): Promise<void> {
  try {
    const r = await api<Ponto>(`/admin/pontos/${p.id}`, { method: 'PATCH', json: dados })
    Object.assign(p, r)
    editando.value = null
  } catch (e) {
    falhou(e)
  }
}

async function regenerar(p: Ponto): Promise<void> {
  const ok = confirm(
    `Gerar um QR novo para “${p.identificador}”? O QR impresso hoje deixará de funcionar e será preciso imprimir de novo.`,
  )
  if (!ok) return
  try {
    Object.assign(p, await api<Ponto>(`/admin/pontos/${p.id}/regenerar-token`, { method: 'POST' }))
    aviso.value = `QR de ${p.identificador} regenerado. Imprima o novo.`
  } catch (e) {
    falhou(e)
  }
}

async function excluir(p: Ponto): Promise<void> {
  if (!confirm(`Excluir “${p.identificador}”?`)) return
  try {
    await api(`/admin/pontos/${p.id}`, { method: 'DELETE' })
    await carregar()
  } catch (e) {
    falhou(e)
  }
}

function baixar(blob: Blob, nome: string, abrir = false): void {
  const url = URL.createObjectURL(blob)
  if (abrir) {
    window.open(url, '_blank', 'noopener')
  } else {
    const a = document.createElement('a')
    a.href = url
    a.download = nome
    a.click()
  }
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}

async function png(p: Ponto): Promise<void> {
  try {
    baixar(await apiArquivo(`/admin/pontos/${p.id}/qrcode.png`), `qrcode-${p.identificador}.png`)
  } catch (e) {
    falhou(e)
  }
}

async function pdf(): Promise<void> {
  const ids = [...selecionados.value]
  const qs = ids.length ? `?${ids.map((i) => `ids=${encodeURIComponent(i)}`).join('&')}` : ''
  try {
    baixar(await apiArquivo(`/admin/pontos/qrcodes.pdf${qs}`), 'qrcodes.pdf', true)
  } catch (e) {
    falhou(e)
  }
}

function alternarSelecao(id: string): void {
  const s = new Set(selecionados.value)
  if (s.has(id)) s.delete(id)
  else s.add(id)
  selecionados.value = s
}

function editar(p: Ponto): void {
  editando.value = p.id
  nomeEdicao.value = p.identificador
}

onMounted(carregar)
</script>

<template>
  <section>
    <h2>Mesas e QR Codes</h2>
    <p class="ajuda">
      Cada ponto tem um QR Code único. Imprima, cole na mesa ou no balcão e o cliente já pode
      pedir pelo celular.
    </p>
    <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    <p v-if="aviso" class="aviso" role="status">{{ aviso }}</p>

    <datalist id="ambientes">
      <option v-for="a in ambientes" :key="a" :value="a" />
    </datalist>
    <div class="criar">
      <form class="cartao" @submit.prevent="criarLote">
        <h3>Criar várias</h3>
        <label>
          Nome
          <input v-model="lote.prefixo" maxlength="30" required />
        </label>
        <label>
          De
          <input v-model.number="lote.inicio" type="number" min="0" max="9999" required />
        </label>
        <label>
          Até
          <input v-model.number="lote.fim" type="number" min="0" max="9999" required />
        </label>
        <label>
          Ambiente (opcional)
          <input v-model="lote.ambiente" maxlength="40" list="ambientes" placeholder="Ex.: Varanda" />
        </label>
        <label>
          Lugares (opcional)
          <input v-model.number="lote.lugares" type="number" min="1" max="99" />
        </label>
        <button class="primario" type="submit">Criar</button>
      </form>
      <form class="cartao" @submit.prevent="criarUm">
        <h3>Criar uma</h3>
        <label>
          Tipo
          <select v-model="novo.tipo">
            <option v-for="(rotulo, t) in TIPOS" :key="t" :value="t">{{ rotulo }}</option>
          </select>
        </label>
        <label>
          Nome
          <input v-model="novo.identificador" maxlength="40" placeholder="Ex.: Balcão" required />
        </label>
        <label>
          Ambiente (opcional)
          <input v-model="novo.ambiente" maxlength="40" list="ambientes" />
        </label>
        <label>
          Lugares (opcional)
          <input v-model.number="novo.lugares" type="number" min="1" max="99" />
        </label>
        <button class="primario" type="submit">Criar</button>
      </form>
    </div>

    <div class="imprimir">
      <button class="primario" type="button" :disabled="!ativos.length" @click="pdf">
        {{
          selecionados.size
            ? `Imprimir ${selecionados.size} selecionado(s) (PDF A4)`
            : 'Imprimir todos os ativos (PDF A4)'
        }}
      </button>
      <button v-if="selecionados.size" type="button" @click="selecionados = new Set()">
        Limpar seleção
      </button>
    </div>

    <p v-if="carregando">Carregando…</p>
    <p v-else-if="!pontos.length" class="ajuda">Nenhum ponto ainda. Crie as mesas acima.</p>
    <table v-else class="tabela">
      <thead>
        <tr>
          <th scope="col"><span class="sr">Selecionar</span></th>
          <th scope="col">Ponto</th>
          <th scope="col">Tipo</th>
          <th scope="col">Ambiente</th>
          <th scope="col">Lugares</th>
          <th scope="col">Situação</th>
          <th scope="col">Ações</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="p in pontos" :key="p.id" :class="{ inativo: !p.ativo }">
          <td>
            <input
              type="checkbox"
              :checked="selecionados.has(p.id)"
              :aria-label="`Selecionar ${p.identificador}`"
              @change="alternarSelecao(p.id)"
            />
          </td>
          <td>
            <form v-if="editando === p.id" @submit.prevent="alterar(p, { identificador: nomeEdicao })">
              <input v-model="nomeEdicao" maxlength="40" aria-label="Nome do ponto" required />
              <button type="submit">Salvar</button>
              <button type="button" @click="editando = null">Cancelar</button>
            </form>
            <template v-else>
              <strong>{{ p.identificador }}</strong>
              <a :href="p.url" target="_blank" rel="noopener" class="link">abrir cardápio</a>
            </template>
          </td>
          <td>
            <select
              :value="p.tipo"
              :aria-label="`Tipo de ${p.identificador}`"
              @change="alterar(p, { tipo: ($event.target as HTMLSelectElement).value as Ponto['tipo'] })"
            >
              <option v-for="(rotulo, t) in TIPOS" :key="t" :value="t">{{ rotulo }}</option>
            </select>
          </td>
          <td>
            <input
              class="ambiente"
              :value="p.ambiente ?? ''"
              maxlength="40"
              list="ambientes"
              placeholder="—"
              :aria-label="`Ambiente de ${p.identificador}`"
              @change="alterar(p, { ambiente: ($event.target as HTMLInputElement).value })"
            />
          </td>
          <td>
            <input
              class="lugares"
              type="number"
              min="1"
              max="99"
              :value="p.lugares ?? ''"
              placeholder="—"
              :aria-label="`Lugares de ${p.identificador}`"
              @change="alterar(p, { lugares: Number(($event.target as HTMLInputElement).value) || null })"
            />
          </td>
          <td>
            <label class="situacao">
              <input
                type="checkbox"
                :checked="p.ativo"
                @change="alterar(p, { ativo: !p.ativo })"
              />
              {{ p.ativo ? 'Ativo' : 'Inativo' }}
            </label>
          </td>
          <td>
            <div class="acoes">
              <button type="button" @click="png(p)">QR (PNG)</button>
              <button type="button" @click="editar(p)">Renomear</button>
              <button type="button" @click="regenerar(p)">Gerar QR novo</button>
              <button type="button" @click="excluir(p)">Excluir</button>
            </div>
          </td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<style scoped>
.lugares {
  width: 4.5rem;
}
.ambiente {
  max-width: 9rem;
}
.ajuda {
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.aviso {
  background: var(--cor-sucesso-fundo);
  color: var(--cor-sucesso);
  padding: 0.5rem 0.75rem;
  border-radius: var(--raio);
}
.criar {
  display: flex;
  flex-wrap: wrap;
  gap: 1rem;
}
.cartao {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  padding: 0.75rem 1rem;
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 0.75rem;
}
.cartao h3 {
  width: 100%;
  margin: 0;
  font-size: 1rem;
}
.cartao label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.cartao input[type='number'] {
  width: 6rem;
}
.imprimir {
  display: flex;
  gap: 0.5rem;
  margin: 1rem 0;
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
  vertical-align: middle;
}
.inativo {
  color: var(--cor-texto-suave);
}
.link {
  display: block;
  font-size: 0.8125rem;
}
.acoes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.25rem;
}
.tabela input[type='checkbox'] {
  width: 22px;
  height: 22px;
  min-height: 0;
  margin: 11px;
  accent-color: var(--cor-primaria);
}
.situacao {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-height: var(--toque-min);
}
.sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
</style>
