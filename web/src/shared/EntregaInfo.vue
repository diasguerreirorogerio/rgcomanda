<script setup lang="ts">
/** Dados do pedido online (retirada ou entrega) para a equipe. */
import type { DadosEntrega } from '@/cliente/tipos'
import { formatarReais, quandoAbre } from './formato'

const FORMA = { dinheiro: 'dinheiro', cartao: 'cartão', pix: 'Pix' }

defineProps<{ entrega: DadosEntrega; compacto?: boolean }>()

function telefone(t: string): string {
  const d = t.replace(/\D/g, '')
  if (d.length === 11) return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`
  if (d.length === 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`
  return t
}
</script>

<template>
  <div class="entrega-info" :class="entrega.modalidade">
    <strong>
      {{ entrega.modalidade === 'entrega' ? '🛵 Entrega' : '🛍 Retirada' }}
      · {{ entrega.nome }}
    </strong>
    <span v-if="entrega.agendado_para" class="hora">
      🕒 Marcado para {{ quandoAbre(entrega.agendado_para) }}
    </span>
    <template v-if="!compacto">
      <span v-if="entrega.telefone">
        📞
        <a :href="`tel:+55${entrega.telefone.replace(/\D/g, '')}`">{{
          telefone(entrega.telefone)
        }}</a>
      </span>
      <span v-if="entrega.modalidade === 'entrega'">
        {{ entrega.endereco
        }}<template v-if="entrega.complemento">, {{ entrega.complemento }}</template> ·
        {{ entrega.bairro }}
      </span>
      <span v-if="entrega.referencia">Ref.: {{ entrega.referencia }}</span>
      <span v-if="entrega.pagar_com">
        💵 Paga em {{ FORMA[entrega.pagar_com]
        }}<template v-if="entrega.troco_para">
          · troco para {{ formatarReais(entrega.troco_para) }}</template
        >
      </span>
    </template>
    <span v-else-if="entrega.bairro">{{ entrega.bairro }}</span>
  </div>
</template>

<style scoped>
.entrega-info {
  display: flex;
  flex-direction: column;
  gap: 0.125rem;
  border-left: 4px solid var(--cor-primaria);
  padding: 0.25rem 0.5rem;
  margin: 0.25rem 0;
}
.hora {
  font-weight: 600;
}
.entrega-info.retirada {
  border-left-color: var(--cor-sucesso);
}
</style>
