<script setup lang="ts">
/** Folha do produto: foto, descrição, adicionais, observação, quantidade e "leve também". */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { formatarReais } from '@/shared/formato'
import { deCentavos, multiplicar, paraCentavos, paraMilesimos } from './centavos'
import { alternar, escolhaUnica, problemaNoGrupo, regraDoGrupo } from './escolhas'
import PrecoProduto from './PrecoProduto.vue'
import { precoAtual, textoServe, type Produto } from './tipos'
import { rotulos } from '@/shared/alergenos'

const props = defineProps<{
  produto: Produto
  sugestoes: Produto[]
  podePedir: boolean
  /** Na equipe: lê o peso da balança (kg em string) para produto vendido por quilo. */
  lerBalanca?: () => Promise<string>
}>()
const emit = defineEmits<{
  fechar: []
  adicionar: [quantidade: string, opcoes: { id: string; nome: string; preco_extra: string }[], obs: string]
  abrir: [produto: Produto]
}>()

const escolhas = ref<Record<string, string[]>>({})
const observacao = ref('')
const rapidas = ref<string[]>([])
const quantidade = ref(1)
const pesoTexto = ref('')
const tentou = ref(false)
const lendoBalanca = ref(false)
const erroBalanca = ref('')

async function usarBalanca(): Promise<void> {
  if (!props.lerBalanca || lendoBalanca.value) return
  lendoBalanca.value = true
  erroBalanca.value = ''
  try {
    pesoTexto.value = (await props.lerBalanca()).replace('.', ',')
  } catch (e) {
    erroBalanca.value = e instanceof Error ? e.message : 'Não foi possível ler a balança.'
  } finally {
    lendoBalanca.value = false
  }
}
const dialogo = ref<HTMLElement | null>(null)

function reiniciar(): void {
  escolhas.value = Object.fromEntries(props.produto.grupos.map((g) => [g.id, []]))
  observacao.value = ''
  rapidas.value = []
  quantidade.value = 1
  pesoTexto.value = ''
  tentou.value = false
}
watch(() => props.produto.id, reiniciar)
reiniciar()

onMounted(async () => {
  await nextTick()
  dialogo.value?.focus()
})

const problemas = computed(() =>
  Object.fromEntries(
    props.produto.grupos.map((g) => [g.id, problemaNoGrupo(g, escolhas.value[g.id]?.length ?? 0)]),
  ),
)

/** Peso digitado ("0,5") em string decimal com até 3 casas, ou null. */
const peso = computed(() => {
  const t = pesoTexto.value.trim().replace(/\./g, '').replace(',', '.')
  if (!/^\d+(\.\d{1,3})?$/.test(t) || Number(t) <= 0 || Number(t) > 999) return null
  return t
})

const quantidadeTexto = computed(() =>
  props.produto.unidade === 'kg' ? peso.value : String(quantidade.value),
)

const opcoesEscolhidas = computed(() =>
  props.produto.grupos.flatMap((g) =>
    g.opcoes.filter((o) => escolhas.value[g.id]?.includes(o.id)),
  ),
)

const total = computed(() => {
  const unit =
    paraCentavos(precoAtual(props.produto)) +
    opcoesEscolhidas.value.reduce((s, o) => s + paraCentavos(o.preco_extra), 0)
  return deCentavos(multiplicar(unit, paraMilesimos(quantidadeTexto.value ?? '0')))
})

const valido = computed(
  () => Object.values(problemas.value).every((p) => p === null) && quantidadeTexto.value !== null,
)

function tocar(grupoId: string, opcaoId: string): void {
  const g = props.produto.grupos.find((x) => x.id === grupoId)!
  escolhas.value[grupoId] = alternar(g, escolhas.value[grupoId] ?? [], opcaoId)
}

/** O que a cozinha recebe: os botões marcados e o texto, em até 200 letras. */
const MAX_OBSERVACAO = 200
const juntar = (botoes: string[]) =>
  [...botoes, observacao.value.trim()].filter(Boolean).join(', ')
const cabe = (o: string) => juntar([...rapidas.value, o]).length <= MAX_OBSERVACAO
const maxTexto = computed(() => {
  const n = rapidas.value.join(', ').length
  return Math.max(0, MAX_OBSERVACAO - (n ? n + 2 : 0))
})
function tocarRapida(o: string): void {
  if (rapidas.value.includes(o)) rapidas.value = rapidas.value.filter((x) => x !== o)
  else if (cabe(o)) rapidas.value = [...rapidas.value, o]
}

function confirmar(): void {
  tentou.value = true
  if (!valido.value || !quantidadeTexto.value) {
    const primeiro = dialogo.value?.querySelector('.grupo.com-problema')
    primeiro?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    return
  }
  emit('adicionar', quantidadeTexto.value, opcoesEscolhidas.value, juntar(rapidas.value))
}

</script>

<template>
  <div class="fundo" @click.self="emit('fechar')">
    <section
      ref="dialogo"
      class="folha"
      role="dialog"
      aria-modal="true"
      :aria-label="produto.nome"
      tabindex="-1"
      @keydown.esc="emit('fechar')"
    >
      <button class="fechar" type="button" aria-label="Fechar" @click="emit('fechar')">✕</button>
      <img v-if="produto.foto_url" class="foto" :src="produto.foto_url" :alt="produto.nome" />
      <div class="corpo">
        <h2>{{ produto.nome }}</h2>
        <p v-if="produto.descricao" class="descricao">{{ produto.descricao }}</p>
        <p v-if="textoServe(produto)" class="descricao">👥 {{ textoServe(produto) }}</p>
        <ul v-if="produto.alergenos?.length" class="alergenos" aria-label="Alérgenos e restrições">
          <li v-for="r in rotulos(produto.alergenos)" :key="r">{{ r }}</li>
        </ul>
        <p class="preco">
          <PrecoProduto :produto="produto" />
          <template v-if="produto.promocao"> · 🏷 {{ produto.promocao }}</template>
        </p>

        <p v-if="!produto.disponivel" class="aviso">Esgotado no momento.</p>
        <p v-else-if="produto.restam" class="aviso">
          Quantidade limitada: restam {{ produto.restam.replace('.', ',') }} hoje.
        </p>

        <template v-if="podePedir && produto.disponivel">
          <fieldset
            v-for="g in produto.grupos"
            :key="g.id"
            class="grupo"
            :class="{ 'com-problema': tentou && problemas[g.id] }"
          >
            <legend>
              <strong>{{ g.nome }}</strong>
              <span class="regra">{{ regraDoGrupo(g) }}</span>
            </legend>
            <p v-if="tentou && problemas[g.id]" class="erro" role="alert">
              ⚠ {{ problemas[g.id] }}
            </p>
            <label v-for="o in g.opcoes" :key="o.id" class="opcao">
              <input
                :type="escolhaUnica(g) ? 'radio' : 'checkbox'"
                :name="`grupo-${g.id}`"
                :checked="escolhas[g.id]?.includes(o.id)"
                :disabled="
                  !escolhaUnica(g) &&
                  !escolhas[g.id]?.includes(o.id) &&
                  (escolhas[g.id]?.length ?? 0) >= g.max_escolhas
                "
                @click="tocar(g.id, o.id)"
              />
              <span class="nome-opcao">{{ o.nome }}</span>
              <span v-if="paraCentavos(o.preco_extra) !== 0" class="extra">
                + {{ formatarReais(o.preco_extra) }}
              </span>
            </label>
          </fieldset>

          <div
            v-if="produto.observacoes_rapidas?.length"
            class="rapidas"
            role="group"
            aria-label="Observações rápidas"
          >
            <button
              v-for="o in produto.observacoes_rapidas"
              :key="o"
              type="button"
              :aria-pressed="rapidas.includes(o)"
              :disabled="!rapidas.includes(o) && !cabe(o)"
              @click="tocarRapida(o)"
            >
              {{ rapidas.includes(o) ? '✓ ' : '' }}{{ o }}
            </button>
          </div>
          <label class="campo">
            <span>Alguma observação?</span>
            <textarea
              v-model="observacao"
              :maxlength="maxTexto"
              rows="2"
              placeholder="Ex.: sem cebola, bem quente"
            />
          </label>

          <div v-if="produto.unidade === 'kg'" class="campo">
            <label for="peso">Quantidade em kg</label>
            <input
              id="peso"
              v-model="pesoTexto"
              inputmode="decimal"
              placeholder="Ex.: 0,500"
              :aria-invalid="tentou && !peso"
            />
            <button
              v-if="lerBalanca"
              type="button"
              class="balanca"
              :disabled="lendoBalanca"
              @click="usarBalanca"
            >
              {{ lendoBalanca ? 'Lendo…' : 'Ler balança' }}
            </button>
            <p v-if="erroBalanca" class="erro" role="alert">⚠ {{ erroBalanca }}</p>
            <p v-if="tentou && !peso" class="erro" role="alert">⚠ Informe o peso, ex.: 0,500</p>
          </div>
        </template>

        <section v-if="sugestoes.length" class="sugestoes">
          <h3>Leve também</h3>
          <ul>
            <li v-for="s in sugestoes" :key="s.id">
              <button type="button" @click="emit('abrir', s)">
                <img v-if="s.foto_thumb_url" :src="s.foto_thumb_url" alt="" />
                <span>{{ s.nome }}</span>
                <strong><PrecoProduto :produto="s" /></strong>
              </button>
            </li>
          </ul>
        </section>
      </div>

      <footer v-if="podePedir && produto.disponivel" class="acoes">
        <div v-if="produto.unidade === 'un'" class="contador" role="group" aria-label="Quantidade">
          <button
            type="button"
            aria-label="Diminuir"
            :disabled="quantidade <= 1"
            @click="quantidade--"
          >
            −
          </button>
          <output aria-live="polite">{{ quantidade }}</output>
          <button
            type="button"
            aria-label="Aumentar"
            :disabled="quantidade >= 99"
            @click="quantidade++"
          >
            +
          </button>
        </div>
        <button class="primario adicionar" type="button" @click="confirmar">
          Adicionar · {{ formatarReais(total) }}
        </button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.alergenos {
  display: flex;
  flex-wrap: wrap;
  gap: 0.3rem;
  list-style: none;
  padding: 0;
  margin: 0.25rem 0 0.5rem;
}
.alergenos li {
  font-size: 0.8rem;
  padding: 0.1rem 0.5rem;
  border-radius: 999px;
  background: var(--cor-fundo-suave, #f4f6f9);
  border: 1px solid var(--cor-borda, #dde3ea);
}
.balanca {
  min-height: 44px;
  margin-top: 0.4rem;
}
.fundo {
  position: fixed;
  inset: 0;
  background: rgb(0 0 0 / 45%);
  display: flex;
  align-items: flex-end;
  justify-content: center;
  z-index: 20;
}
.folha {
  position: relative;
  background: var(--cor-fundo);
  width: 100%;
  max-width: 560px;
  max-height: 92dvh;
  border-radius: 16px 16px 0 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  outline: none;
}
.fechar {
  position: absolute;
  top: 0.5rem;
  right: 0.5rem;
  border-radius: 50%;
  background: rgb(255 255 255 / 92%);
  z-index: 1;
}
.foto {
  width: 100%;
  aspect-ratio: 4 / 3;
  object-fit: cover;
  max-height: 38dvh;
}
.corpo {
  overflow-y: auto;
  padding: 1rem;
  flex: 1;
}
h2 {
  margin: 0 2.5rem 0.25rem 0;
}
.descricao {
  color: var(--cor-texto-suave);
  margin: 0.25rem 0;
}
.preco {
  font-weight: 700;
  font-size: 1.125rem;
}
.aviso {
  background: var(--cor-fundo-suave);
  padding: 0.75rem;
  border-radius: var(--raio);
}
.grupo {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
  margin: 0 0 1rem;
  padding: 0.5rem 0.75rem;
}
.grupo.com-problema {
  border: 2px solid var(--cor-erro);
}
legend {
  display: flex;
  gap: 0.5rem;
  align-items: baseline;
  padding: 0 0.25rem;
}
.regra {
  font-size: 0.8125rem;
  color: var(--cor-texto-suave);
}
.opcao {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  min-height: var(--toque-min);
  border-bottom: 1px solid var(--cor-fundo-suave);
}
.opcao:last-child {
  border-bottom: 0;
}
.opcao input {
  width: 22px;
  height: 22px;
  min-height: 0;
  accent-color: var(--cor-primaria);
}
.nome-opcao {
  flex: 1;
}
.extra {
  color: var(--cor-texto-suave);
}
.rapidas {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 0.75rem;
}
.rapidas button {
  min-height: 44px;
  padding: 0 0.875rem;
  border: 1px solid var(--cor-borda);
  border-radius: 999px;
  background: none;
  color: inherit;
  font: inherit;
}
.rapidas button[aria-pressed='true'] {
  border: 2px solid currentColor;
  font-weight: 600;
}
.campo {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  margin-bottom: 1rem;
}
textarea {
  font: inherit;
  padding: 0.5rem 0.75rem;
  border-radius: var(--raio);
  border: 1px solid var(--cor-borda-campo);
}
.erro {
  color: var(--cor-erro);
  margin: 0.25rem 0;
  font-weight: 600;
}
.sugestoes h3 {
  font-size: 1rem;
}
.sugestoes ul {
  list-style: none;
  padding: 0;
  display: flex;
  gap: 0.5rem;
  overflow-x: auto;
}
.sugestoes button {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.25rem;
  padding: 0.5rem;
  width: 8.5rem;
  text-align: left;
}
.sugestoes img {
  width: 100%;
  aspect-ratio: 1;
  object-fit: cover;
  border-radius: 8px;
}
.acoes {
  display: flex;
  gap: 0.75rem;
  padding: 0.75rem 1rem calc(0.75rem + env(safe-area-inset-bottom));
  border-top: 1px solid var(--cor-borda);
}
.contador {
  display: flex;
  align-items: center;
  gap: 0.25rem;
}
.contador output {
  min-width: 2ch;
  text-align: center;
  font-weight: 700;
}
.adicionar {
  flex: 1;
}
</style>
