<script setup lang="ts">
/** Folha de pagamento Pix do cliente. Quem confirma é o banco (via servidor):
 * a tela só mostra o status que chega por SSE ou consulta. */
import QrPix from '@/shared/pix/QrPix.vue'
import { segundosRestantes, type PixInfo } from '@/shared/pix/pix'

defineProps<{ pix: PixInfo; ocupado: boolean; erro: string | null }>()
const emit = defineEmits<{ fechar: []; simular: []; novo: [] }>()
</script>

<template>
  <div class="fundo-pix" @click.self="emit('fechar')">
    <section class="folha-pix" role="dialog" aria-modal="true" aria-labelledby="t-pix">
      <h2 id="t-pix">
        {{ pix.descricao?.startsWith('Pedido') ? `Pagar ${pix.descricao}` : 'Pagar com Pix' }}
      </h2>

      <template v-if="pix.status === 'pago'">
        <p class="icone" aria-hidden="true">✓</p>
        <p class="ok" role="status">Pagamento confirmado!</p>
        <p v-if="pix.pedido_id">Seu pedido já foi para a cozinha.</p>
        <button type="button" class="primario" @click="emit('fechar')">Fechar</button>
      </template>

      <template v-else-if="pix.status === 'pendente' && segundosRestantes(pix.expira_em) > 0">
        <QrPix :pix="pix" />
        <p class="dica">
          Abra o app do seu banco, escolha <strong>Pix › Ler QR Code</strong> ou
          <strong>Pix copia e cola</strong>.
        </p>
        <p v-if="pix.modo === 'psp'" class="espera" role="status" aria-live="polite">
          <span class="pulso" aria-hidden="true" /> Aguardando a confirmação do banco…
        </p>
        <p v-else class="espera" role="status">
          Depois de pagar, mostre o comprovante ao atendente ou no caixa.
        </p>
        <button v-if="pix.simulavel" type="button" class="dev" :disabled="ocupado" @click="emit('simular')">
          Simular pagamento (ambiente de testes)
        </button>
        <button type="button" @click="emit('fechar')">Pagar depois</button>
      </template>

      <template v-else>
        <p role="status">Este código Pix expirou. Gere outro para pagar.</p>
        <button type="button" class="primario" :disabled="ocupado" @click="emit('novo')">
          Gerar novo Pix
        </button>
        <button type="button" @click="emit('fechar')">Fechar</button>
      </template>

      <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>
    </section>
  </div>
</template>

<style scoped>
.fundo-pix {
  position: fixed;
  inset: 0;
  background: rgb(0 0 0 / 45%);
  display: flex;
  align-items: flex-end;
  justify-content: center;
  z-index: 40;
}
.folha-pix {
  background: var(--cor-fundo);
  border-radius: 16px 16px 0 0;
  padding: 1.25rem 1rem 1.5rem;
  width: 100%;
  max-width: 480px;
  max-height: 95vh;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  text-align: center;
}
.folha-pix h2 {
  margin: 0;
  font-size: 1.125rem;
}
.folha-pix > button {
  min-height: var(--toque-min);
}
.icone {
  font-size: 2.5rem;
  margin: 0;
  color: var(--cor-sucesso);
}
.ok {
  font-weight: 700;
  color: var(--cor-sucesso);
  margin: 0;
}
.dica,
.espera {
  font-size: 0.875rem;
  color: var(--cor-texto-suave);
  margin: 0;
}
.espera {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
}
.pulso {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--cor-sucesso);
  animation: pulso 1.2s infinite;
}
@keyframes pulso {
  50% {
    opacity: 0.25;
  }
}
@media (prefers-reduced-motion: reduce) {
  .pulso {
    animation: none;
  }
}
.dev {
  border-style: dashed;
}
.erro {
  color: var(--cor-erro);
  margin: 0;
}
</style>
