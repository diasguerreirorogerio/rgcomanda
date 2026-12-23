<script setup lang="ts">
/**
 * Lançar pedido pela mesa: o mesmo cardápio do cliente, com origem
 * "atendente" (não passa pela confirmação). Carrinho próprio por ponto.
 */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ErroApi } from '@/shared/api'
import { formatarReais } from '@/shared/formato'
import CarrinhoFolha from '@/cliente/CarrinhoFolha.vue'
import PrecoProduto from '@/cliente/PrecoProduto.vue'
import ProdutoFolha from '@/cliente/ProdutoFolha.vue'
import { filtrarCardapio } from '@/cliente/busca'
import { useCarrinho } from '@/cliente/carrinho'
import type { Cardapio, Categoria, PedidoCriado, Produto } from '@/cliente/tipos'
import { mensagemDeErro, numeroPedido, useSalao } from './salao'
import { cardapioGuardado, guardarCardapio, useFilaOffline } from './filaOffline'
import RodizioInicio from './RodizioInicio.vue'

const props = defineProps<{ pontoId: string }>()
const route = useRoute()
const router = useRouter()
const salao = useSalao()
const carrinho = useCarrinho()
const fila = useFilaOffline()
const guardadoOffline = ref(false)
const cardapioAntigo = ref(false)

const sessaoId = computed(() => (typeof route.query.sessao === 'string' ? route.query.sessao : null))
const ponto = computed(() => salao.mesas.find((m) => m.id === props.pontoId))
const cardapio = ref<Cardapio | null>(null)
const erroCarga = ref<string | null>(null)
const busca = ref('')
const categoriaSel = ref<string | null>(null)
const produtoAberto = ref<Produto | null>(null)
const carrinhoAberto = ref(false)
const enviando = ref(false)
const erroEnvio = ref<string | null>(null)
const errosItens = ref<Record<string, string>>({})
const enviado = ref<PedidoCriado | null>(null)

carrinho.iniciar(`atendente:${props.pontoId}:${sessaoId.value ?? 'nova'}`)

const categoriaDoProduto = computed(() => {
  const m = new Map<string, Categoria>()
  for (const c of cardapio.value?.categorias ?? []) for (const p of c.produtos) m.set(p.id, c)
  return m
})
const porId = computed(() => {
  const m = new Map<string, Produto>()
  for (const c of cardapio.value?.categorias ?? []) for (const p of c.produtos) m.set(p.id, p)
  return m
})
const visiveis = computed(() => {
  const cats = filtrarCardapio(cardapio.value?.categorias ?? [], busca.value)
  if (busca.value.trim() || !categoriaSel.value) return cats
  return cats.filter((c) => c.id === categoriaSel.value)
})

const podePedir = (p: Produto) => p.disponivel && !!categoriaDoProduto.value.get(p.id)?.disponivel_agora
const sugestoes = computed(() =>
  (produtoAberto.value?.sugestoes ?? [])
    .map((id) => porId.value.get(id))
    .filter((p): p is Produto => !!p && podePedir(p)),
)

/** Peso estável da balança da loja (agente local), em kg. */
async function lerBalanca(): Promise<string> {
  try {
    return (await api<{ peso_kg: string }>('/atendente/balanca')).peso_kg
  } catch (e) {
    throw new Error(e instanceof ErroApi ? e.message : 'Não foi possível ler a balança.')
  }
}

function adicionar(
  quantidade: string,
  opcoes: { id: string; nome: string; preco_extra: string }[],
  obs: string,
): void {
  if (!produtoAberto.value) return
  carrinho.adicionar(produtoAberto.value, quantidade, opcoes, obs)
  produtoAberto.value = null
  errosItens.value = {}
  erroEnvio.value = null
}

async function enviar(): Promise<void> {
  if (enviando.value || !carrinho.itens.length) return
  enviando.value = true
  erroEnvio.value = null
  errosItens.value = {}
  const url = sessaoId.value
    ? `/atendente/sessoes/${sessaoId.value}/pedidos`
    : `/atendente/pontos/${props.pontoId}/pedidos`
  try {
    enviado.value = await api<PedidoCriado>(url, {
      method: 'POST',
      json: carrinho.corpoDoPedido(),
      headers: { 'Idempotency-Key': carrinho.chaveDoEnvio() },
    })
    carrinho.limpar()
    carrinhoAberto.value = false
    void salao.carregar()
  } catch (e) {
    if (e instanceof ErroApi && e.codigo === 'itens_invalidos') {
      const m: Record<string, string> = {}
      for (const it of (e.detalhes.itens ?? []) as { indice: number; mensagem: string }[]) {
        const item = carrinho.itens[it.indice]
        if (item) m[item.chave] = it.mensagem
      }
      errosItens.value = m
      erroEnvio.value = 'Ajuste os itens marcados e envie de novo.'
    } else if (e instanceof ErroApi && e.status === 0) {
      // Sem internet: guarda no aparelho e reenvia sozinho quando voltar.
      const qtd = carrinho.quantidadeItens
      fila.guardar({
        id: carrinho.chaveDoEnvio(),
        url,
        corpo: carrinho.corpoDoPedido(),
        rotulo: `${ponto.value?.identificador ?? 'Pedido'} · ${qtd} ${qtd === 1 ? 'item' : 'itens'}`,
      })
      carrinho.limpar()
      carrinhoAberto.value = false
      guardadoOffline.value = true
    } else {
      erroEnvio.value = mensagemDeErro(e, 'Não foi possível enviar.')
    }
  } finally {
    enviando.value = false
  }
}

function verConta(): void {
  if (enviado.value)
    void router.push({ name: 'atendente-sessao', params: { id: enviado.value.sessao.id } })
}

onMounted(async () => {
  if (!salao.carregado) void salao.carregar()
  try {
    cardapio.value = await api<Cardapio>('/atendente/cardapio')
    guardarCardapio(cardapio.value)
  } catch (e) {
    const copia = e instanceof ErroApi && e.status === 0 ? cardapioGuardado<Cardapio>() : null
    if (copia) {
      cardapio.value = copia
      cardapioAntigo.value = true
    } else {
      erroCarga.value = mensagemDeErro(e, 'Não foi possível carregar o cardápio.')
    }
  }
})
</script>

<template>
  <p>
    <RouterLink v-if="sessaoId" :to="{ name: 'atendente-sessao', params: { id: sessaoId } }">← Conta</RouterLink>
    <RouterLink v-else :to="{ name: 'atendente' }">← Mesas</RouterLink>
  </p>
  <h2>Lançar pedido · {{ ponto?.identificador ?? '…' }}</h2>
  <RodizioInicio v-if="ponto?.tipo === 'mesa' && !sessaoId && !ponto.sessoes.length" :ponto-id="pontoId" />
  <p v-if="erroCarga" class="erro" role="alert">⚠ {{ erroCarga }}</p>
  <p v-if="cardapioAntigo" class="aviso-offline" role="status">
    Sem internet: usando a última cópia do cardápio. O preço que vale é o do servidor.
  </p>

  <template v-if="cardapio">
    <input v-model="busca" type="search" class="busca" placeholder="Buscar produto" aria-label="Buscar produto" />
    <nav v-if="!busca" class="categorias" aria-label="Categorias">
      <button type="button" :aria-pressed="categoriaSel === null" @click="categoriaSel = null">Todas</button>
      <button
        v-for="c in cardapio.categorias"
        :key="c.id"
        type="button"
        :aria-pressed="categoriaSel === c.id"
        @click="categoriaSel = c.id"
      >
        {{ c.nome }}
      </button>
    </nav>

    <section v-for="c in visiveis" :key="c.id" :aria-label="c.nome">
      <h3>{{ c.nome }} <small v-if="!c.disponivel_agora">(fora do horário)</small></h3>
      <ul class="produtos">
        <li v-for="p in c.produtos" :key="p.id">
          <button type="button" class="produto" :disabled="!podePedir(p)" @click="produtoAberto = p">
            <span>{{ p.nome }}</span>
            <span v-if="!p.disponivel" class="indisponivel">Indisponível</span>
            <span class="preco"><PrecoProduto :produto="p" /></span>
          </button>
        </li>
      </ul>
    </section>
    <p v-if="busca && !visiveis.length" class="vazio">Nada encontrado para “{{ busca }}”.</p>
  </template>

  <div v-if="carrinho.itens.length" class="barra">
    <button class="primario" type="button" @click="carrinhoAberto = true">
      Ver pedido ({{ carrinho.quantidadeItens }}) · {{ formatarReais(carrinho.total) }}
    </button>
  </div>

  <ProdutoFolha
    v-if="produtoAberto"
    :produto="produtoAberto"
    :sugestoes="sugestoes"
    :pode-pedir="podePedir(produtoAberto)"
    :ler-balanca="lerBalanca"
    @fechar="produtoAberto = null"
    @adicionar="adicionar"
    @abrir="produtoAberto = $event"
  />
  <CarrinhoFolha
    v-if="carrinhoAberto"
    :enviando="enviando"
    :erro="erroEnvio"
    :erros-itens="errosItens"
    :pede-nome="ponto?.tipo !== 'mesa' && !sessaoId"
    @fechar="carrinhoAberto = false"
    @enviar="enviar"
  />

  <div v-if="guardadoOffline" class="fundo">
    <section class="confirmacao" role="alertdialog" aria-labelledby="t-guardado">
      <h2 id="t-guardado">Pedido guardado no aparelho</h2>
      <p>Sem internet agora. Ele vai para a cozinha sozinho assim que a conexão voltar, sem duplicar.</p>
      <button class="primario" type="button" @click="guardadoOffline = false">Lançar mais</button>
      <RouterLink :to="{ name: 'atendente' }">Voltar às mesas</RouterLink>
    </section>
  </div>

  <div v-if="enviado" class="fundo">
    <section class="confirmacao" role="alertdialog" aria-labelledby="t-lancado">
      <h2 id="t-lancado">Pedido {{ numeroPedido(enviado.pedido.numero) }} lançado</h2>
      <p>{{ enviado.pedido.status === 'pronto' ? 'Sem preparo: já está pronto para entregar.' : 'Enviado para a cozinha.' }}</p>
      <button class="primario" type="button" @click="verConta">Ver conta</button>
      <button type="button" @click="enviado = null">Lançar mais</button>
    </section>
  </div>
</template>

<style scoped>
.aviso-offline {
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
  border-radius: var(--raio);
  padding: 0.5rem 0.75rem;
}
h2 {
  margin: 0 0 0.5rem;
  font-size: 1.125rem;
}
h3 {
  font-size: 1rem;
  margin: 1rem 0 0.25rem;
}
h3 small {
  font-weight: 400;
  color: var(--cor-texto-suave);
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
.vazio {
  color: var(--cor-texto-suave);
}
.busca {
  width: 100%;
  min-height: var(--toque-min);
  font: inherit;
  padding: 0 0.75rem;
}
.categorias {
  display: flex;
  gap: 0.375rem;
  overflow-x: auto;
  padding: 0.5rem 0;
}
.categorias button {
  white-space: nowrap;
}
.categorias button[aria-pressed='true'] {
  background: var(--cor-primaria);
  color: #fff;
  border-color: var(--cor-primaria);
}
.produtos {
  list-style: none;
  padding: 0;
  margin: 0;
}
.produto {
  width: 100%;
  display: flex;
  gap: 0.5rem;
  align-items: center;
  text-align: left;
  min-height: var(--toque-min);
  margin-bottom: 0.25rem;
}
.produto span:first-child {
  flex: 1;
}
.indisponivel {
  font-size: 0.75rem;
  color: var(--cor-erro);
  font-weight: 600;
}
.preco {
  font-weight: 600;
}
.barra {
  position: sticky;
  bottom: 0;
  padding: 0.5rem 0;
  background: var(--cor-fundo);
}
.barra button {
  width: 100%;
}
.fundo {
  position: fixed;
  inset: 0;
  background: rgb(0 0 0 / 45%);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 40;
}
.confirmacao {
  background: var(--cor-fundo);
  border-radius: 1rem;
  padding: 1.25rem;
  width: min(24rem, 92%);
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  text-align: center;
}
</style>
