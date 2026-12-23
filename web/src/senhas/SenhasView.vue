<script setup lang="ts">
/**
 * Painel de senhas na TV (link secreto da loja, sem login): números em
 * preparo e prontos para retirar. Lê o servidor a cada 4 s e, se a loja
 * quiser, chama em voz alta cada número que fica pronto.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { BRAND, RODAPE } from '@/shared/brand'
import { useTelaAcesa } from '@/shared/telaAcesa'
import { frase, novosProntos, numeroSenha, type PainelSenhas, type Senha } from './senhas'

const props = defineProps<{ token: string }>()

useTelaAcesa()
const painel = ref<PainelSenhas | null>(null)
const erro = ref<string | null>(null)
const semConexao = ref(false)
const destaque = ref<number | null>(null)
const somLiberado = ref(false)
let anteriores: Senha[] | null = null
let timer: ReturnType<typeof setInterval> | null = null
let timerDestaque: ReturnType<typeof setTimeout> | null = null

const cor = computed(() => painel.value?.loja.cor_primaria || BRAND.cores.primaria)

function falar(texto: string): void {
  if (!somLiberado.value || !('speechSynthesis' in window)) return
  const u = new SpeechSynthesisUtterance(texto)
  u.lang = 'pt-BR'
  window.speechSynthesis.speak(u)
}

async function ler(): Promise<void> {
  try {
    const p = await api<PainelSenhas>(`/publico/senhas/${encodeURIComponent(props.token)}`)
    const novos = novosProntos(anteriores, p.prontos)
    anteriores = p.prontos
    painel.value = p
    erro.value = null
    semConexao.value = false
    if (novos.length) {
      destaque.value = novos[0].numero
      if (timerDestaque) clearTimeout(timerDestaque)
      timerDestaque = setTimeout(() => (destaque.value = null), 8000)
      if (p.falar) for (const s of novos) falar(frase(s))
    }
  } catch (e) {
    if (e instanceof ErroApi && e.status === 404) {
      erro.value = 'Este painel não existe ou foi desligado. Peça um link novo no admin da loja.'
      if (timer) clearInterval(timer)
    } else {
      semConexao.value = true
    }
  }
}

function telaCheia(): void {
  somLiberado.value = true // o navegador só libera a voz depois de um toque
  void document.documentElement.requestFullscreen?.().catch(() => undefined)
}

onMounted(() => {
  void ler()
  timer = setInterval(() => void ler(), 4000)
})
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
  if (timerDestaque) clearTimeout(timerDestaque)
})
</script>

<template>
  <div class="tv" :style="{ '--cor': cor }" @click="telaCheia">
    <p v-if="erro" class="erro" role="alert">{{ erro }}</p>
    <template v-else-if="painel">
      <header>
        <img v-if="painel.loja.logo_url" :src="painel.loja.logo_url" alt="" />
        <h1>{{ painel.loja.nome }}</h1>
        <span v-if="semConexao" class="offline" role="status">Sem conexão, tentando de novo…</span>
        <span v-else-if="painel.falar && !somLiberado" class="dica">Toque na tela para ligar a voz</span>
      </header>
      <main>
        <section class="coluna preparando" aria-labelledby="t-prep">
          <h2 id="t-prep">Preparando</h2>
          <ul>
            <li v-for="s in painel.preparando" :key="s.numero">
              {{ numeroSenha(s.numero) }}<small v-if="s.nome"> {{ s.nome }}</small>
            </li>
          </ul>
          <p v-if="!painel.preparando.length" class="vazio">Nenhum pedido em preparo</p>
        </section>
        <section class="coluna prontos" aria-labelledby="t-pronto" aria-live="polite">
          <h2 id="t-pronto">Pronto, pode retirar</h2>
          <ul>
            <li v-for="s in painel.prontos" :key="s.numero" :class="{ destaque: destaque === s.numero }">
              {{ numeroSenha(s.numero) }}<small v-if="s.nome"> {{ s.nome }}</small>
            </li>
          </ul>
          <p v-if="!painel.prontos.length" class="vazio">Nenhum pedido pronto</p>
        </section>
      </main>
    </template>
    <p v-else class="carregando">Carregando…</p>
    <footer>{{ RODAPE }}</footer>
  </div>
</template>

<style scoped>
.tv {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  background: var(--tv-fundo);
  color: var(--tv-texto);
  font-size: clamp(1rem, 2vw, 2rem);
}
header {
  display: flex;
  align-items: center;
  gap: 1rem;
  padding: 1rem 2rem;
  background: var(--cor);
}
header img {
  height: 3rem;
}
header h1 {
  margin: 0;
  flex: 1;
}
.offline,
.dica {
  font-size: 0.7em;
  opacity: 0.85;
}
main {
  flex: 1;
  display: grid;
  grid-template-columns: 1fr 1fr;
}
.coluna {
  padding: 1rem 2rem;
}
.prontos {
  background: var(--tv-prontos);
  color: #fff;
}
h2 {
  margin: 0 0 1rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
ul {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 1rem;
}
li {
  font-size: 2.5em;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
}
li small {
  display: block;
  font-size: 0.35em;
  font-weight: 500;
}
.prontos li.destaque {
  animation: pisca 1s ease-in-out 6;
  color: var(--tv-destaque);
}
@keyframes pisca {
  50% {
    opacity: 0.3;
  }
}
.vazio,
.carregando,
.erro {
  opacity: 0.7;
  padding: 2rem;
}
footer {
  text-align: center;
  font-size: 0.6em;
  opacity: 0.6;
  padding: 0.5rem;
}
</style>
