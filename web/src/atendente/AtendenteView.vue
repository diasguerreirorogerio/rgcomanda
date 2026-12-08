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

const salao = useSalao()
const somAtivo = ref(false)
let audio: AudioContext | null = null

function aoAviso(a: AvisoEquipe): void {
  if (avisoChama(a)) {
    if (somAtivo.value && audio) bipe(audio)
    navigator.vibrate?.(200)
  }
  salao.recarregarEmBreve()
}

const { estado } = useTempoReal({ aoAviso, aoConectar: () => salao.recarregarEmBreve() })

async function ativarSom(): Promise<void> {
  const Ctx = window.AudioContext
  if (!Ctx) return
  audio ??= new Ctx()
  await audio.resume()
  somAtivo.value = !somAtivo.value
  if (somAtivo.value) bipe(audio)
}

onMounted(() => void salao.carregar())
onBeforeUnmount(() => {
  salao.parar()
  void audio?.close()
})
</script>

<template>
  <AreaInterna titulo="Atendente">
    <template #menu>
      <RouterLink :to="{ name: 'atendente' }" class="aba" exact-active-class="ativa">Mesas</RouterLink>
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
    <RouterView />
  </AreaInterna>
</template>

<style scoped>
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
  background: #b91c1c;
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
  color: #15803d;
}
.conexao.desconectado {
  color: #b91c1c;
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
  color: #b91c1c;
  font-weight: 600;
}
</style>
