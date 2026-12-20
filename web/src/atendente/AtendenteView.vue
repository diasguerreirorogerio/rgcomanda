<script setup lang="ts">
/**
 * Atendente (PWA mobile): moldura com abas Mesas e Avisos. Mantém o WebSocket
 * da loja e avisa as telas abertas pelo store do salão.
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import AreaInterna from '@/shared/components/AreaInterna.vue'
import { useTempoReal, type AvisoEquipe } from '@/shared/tempoReal'
import { bipe } from '@/painel/painel'
import { avisoChama, useSalao } from './salao'
import { useFilaOffline } from './filaOffline'

const salao = useSalao()
const fila = useFilaOffline()
const somAtivo = ref(false)
let audio: AudioContext | null = null
const estoqueBaixo = ref<string | null>(null)
let timerEstoque: ReturnType<typeof setTimeout> | null = null

function aoAviso(a: AvisoEquipe): void {
  if (a.tipo === 'estoque.baixo') {
    estoqueBaixo.value = `Estoque baixo: ${a.nome} (restam ${String(a.saldo).replace('.', ',')} ${a.unidade})`
    if (timerEstoque) clearTimeout(timerEstoque)
    timerEstoque = setTimeout(() => (estoqueBaixo.value = null), 15000)
    return
  }
  if (a.tipo === 'fila.mesa_livre') {
    const f = a as AvisoEquipe & { mesa?: string; nome?: string; pessoas?: number }
    estoqueBaixo.value = `${f.mesa} ficou livre. Próximo da fila: ${f.nome} (${f.pessoas} pessoa(s)).`
    if (timerEstoque) clearTimeout(timerEstoque)
    timerEstoque = setTimeout(() => (estoqueBaixo.value = null), 30000)
    if (somAtivo.value && audio) bipe(audio)
    return
  }
  if (avisoChama(a)) {
    if (somAtivo.value && audio) bipe(audio)
    navigator.vibrate?.(200)
  }
  salao.recarregarEmBreve()
}

const { estado } = useTempoReal({
  aoAviso,
  aoConectar: () => {
    salao.recarregarEmBreve()
    void enviarFila()
  },
})

async function ativarSom(): Promise<void> {
  const Ctx = window.AudioContext
  if (!Ctx) return
  audio ??= new Ctx()
  await audio.resume()
  somAtivo.value = !somAtivo.value
  if (somAtivo.value) bipe(audio)
}

async function enviarFila(): Promise<void> {
  if (await fila.enviarPendentes()) salao.recarregarEmBreve()
}

onMounted(() => {
  void salao.carregar()
  fila.iniciar()
})
onBeforeUnmount(() => {
  salao.parar()
  fila.parar()
  if (timerEstoque) clearTimeout(timerEstoque)
  void audio?.close()
})
</script>

<template>
  <AreaInterna titulo="Atendente">
    <template #menu>
      <RouterLink :to="{ name: 'atendente' }" class="aba" exact-active-class="ativa">Mesas</RouterLink>
      <RouterLink :to="{ name: 'atendente-reservas' }" class="aba" active-class="ativa">Reservas</RouterLink>
      <RouterLink :to="{ name: 'atendente-fila' }" class="aba" active-class="ativa">Fila</RouterLink>
      <RouterLink :to="{ name: 'atendente-avisos' }" class="aba" active-class="ativa">
        Avisos
        <span v-if="salao.totalAvisos" class="selo" :aria-label="`${salao.totalAvisos} avisos`">
          {{ salao.totalAvisos }}
        </span>
      </RouterLink>
      <span class="conexao" :class="estado" role="status">
        <span aria-hidden="true">●</span>
        {{ estado === 'conectado' ? 'Ao vivo' : estado === 'conectando' ? 'Conectando…' : 'Sem conexão' }}
      </span>
      <button type="button" class="som" :aria-pressed="somAtivo" @click="ativarSom">
        {{ somAtivo ? '🔔' : '🔕' }}<span class="sr">{{ somAtivo ? 'Som ligado' : 'Ativar som' }}</span>
      </button>
    </template>
    <p v-if="salao.erro" class="erro" role="alert">⚠ {{ salao.erro }}</p>
    <section v-if="fila.itens.length" class="fila" aria-label="Pedidos guardados sem internet">
      <p v-if="fila.pendentes.length">
        📶 {{ fila.pendentes.length }} {{ fila.pendentes.length === 1 ? 'pedido guardado' : 'pedidos guardados' }}
        sem internet. Vão sozinhos quando a conexão voltar.
        <button type="button" :disabled="fila.enviando" @click="enviarFila">
          {{ fila.enviando ? 'Enviando…' : 'Enviar agora' }}
        </button>
      </p>
      <p v-for="r in fila.recusados" :key="r.id" class="erro">
        {{ r.rotulo }} não foi aceito: {{ r.erro }}
        <button type="button" @click="fila.descartar(r.id)">Descartar</button>
      </p>
    </section>
    <p v-if="estoqueBaixo" class="estoque-baixo" role="status">
      📦 {{ estoqueBaixo }}
      <button type="button" aria-label="Fechar aviso" @click="estoqueBaixo = null">✕</button>
    </p>
    <RouterView />
  </AreaInterna>
</template>

<style scoped>
.fila {
  background: var(--cor-primaria-fundo);
  color: var(--cor-primaria-escura);
  border-radius: var(--raio);
  padding: 0.25rem 0.75rem;
}
.fila button {
  margin-left: 0.5rem;
}
.estoque-baixo {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.5rem;
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
  border-radius: var(--raio);
  padding: 0.5rem 0.75rem;
}
.aba {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  min-height: var(--toque-min);
  padding: 0 1rem;
  border-radius: var(--raio);
  text-decoration: none;
  color: var(--cor-texto);
}
.ativa {
  background: var(--cor-fundo-suave);
  font-weight: 600;
  color: var(--cor-primaria-escura);
}
.selo {
  background: var(--cor-erro);
  color: #fff;
  border-radius: 999px;
  min-width: 1.5rem;
  padding: 0 0.4rem;
  font-size: 0.8125rem;
  font-weight: 700;
  text-align: center;
}
.conexao {
  margin-left: auto;
  align-self: center;
  font-size: 0.8125rem;
  color: var(--cor-texto-suave);
}
.conexao.conectado span {
  color: var(--cor-sucesso);
}
.conexao.desconectado {
  color: var(--cor-erro);
  font-weight: 600;
}
.som {
  min-width: var(--toque-min);
}
.sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}
.erro {
  color: var(--cor-erro);
  font-weight: 600;
}
</style>
