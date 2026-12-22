<script setup lang="ts">
/** Nota de 1 a 5 (e um comentário opcional) depois que a conta fecha. */
import { ref } from 'vue'
import { api, ErroApi } from '@/shared/api'

const props = defineProps<{ token: string; sessaoId: string; cabecalhos: Record<string, string> }>()

const nota = ref(0)
const comentario = ref('')
const ocupado = ref(false)
const enviada = ref(false)
const erro = ref<string | null>(null)
/** Nota boa e loja com link configurado: convite para avaliar no Google. */
const google = ref<string | null>(null)

function linkGoogleSeguro(url: string | null | undefined): string | null {
  if (!url) return null
  try {
    const u = new URL(url)
    const host = u.hostname.toLowerCase()
    const hosts = ['g.page', 'maps.app.goo.gl', 'goo.gl', 'google.com', 'google.com.br']
    if (u.protocol !== 'https:') return null
    return hosts.some((h) => host === h || host.endsWith('.' + h)) ? u.toString() : null
  } catch {
    return null
  }
}

async function enviar(): Promise<void> {
  if (!nota.value || ocupado.value) return
  ocupado.value = true
  erro.value = null
  try {
    const r = await api<{ google_url?: string | null }>(`/publico/${encodeURIComponent(props.token)}/avaliacao`, {
      method: 'POST',
      json: { sessao_id: props.sessaoId, nota: nota.value, comentario: comentario.value.trim() || null },
      headers: props.cabecalhos,
    })
    google.value = linkGoogleSeguro(r.google_url)
    enviada.value = true
  } catch (e) {
    if (e instanceof ErroApi && e.codigo === 'ja_avaliada') enviada.value = true
    else erro.value = e instanceof ErroApi ? e.message : 'Não foi possível enviar.'
  } finally {
    ocupado.value = false
  }
}
</script>

<template>
  <section class="avaliacao" aria-labelledby="t-avaliacao">
    <div v-if="enviada">
      <p role="status">Obrigado pela avaliação!</p>
      <template v-if="google">
        <p>Que bom que gostou! Pode contar isso no Google também?</p>
        <a :href="google" class="botao primario" target="_blank" rel="noopener noreferrer">
          Avaliar no Google
        </a>
      </template>
    </div>
    <form v-else @submit.prevent="enviar">
      <h3 id="t-avaliacao">Como foi o atendimento?</h3>
      <div class="estrelas" role="radiogroup" aria-label="Nota de 1 a 5">
        <button
          v-for="n in 5"
          :key="n"
          type="button"
          role="radio"
          :aria-checked="nota === n"
          :aria-label="`${n} ${n === 1 ? 'estrela' : 'estrelas'}`"
          :class="{ marcada: n <= nota }"
          @click="nota = n"
        >
          ★
        </button>
      </div>
      <textarea v-model="comentario" maxlength="500" rows="2" placeholder="Quer deixar um comentário? (opcional)" />
      <button type="submit" class="primario" :disabled="!nota || ocupado">Enviar avaliação</button>
      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    </form>
  </section>
</template>

<style scoped>
.avaliacao {
  margin-top: 1.5rem;
  text-align: center;
}
.estrelas {
  display: flex;
  justify-content: center;
  gap: 0.25rem;
}
.estrelas button {
  font-size: 2rem;
  min-width: 44px;
  min-height: 44px;
  background: none;
  border: none;
  color: var(--cor-borda);
}
.estrelas button.marcada {
  color: var(--cor-aviso-borda);
}
textarea {
  width: 100%;
  margin: 0.5rem 0;
}
.erro {
  color: var(--cor-erro);
}
</style>
