<script setup lang="ts">
/** Preço do produto; em promoção, o preço normal riscado ao lado do que vale agora. */
import { formatarReais } from '@/shared/formato'
import { precoAtual, type Produto } from './tipos'

defineProps<{ produto: Produto }>()
</script>

<template>
  <span class="preco-produto">
    <s v-if="produto.preco_promocional" aria-hidden="true">{{ formatarReais(produto.preco) }}</s
    ><span v-if="produto.preco_promocional" class="so-leitor"
      >De {{ formatarReais(produto.preco) }} por
    </span>
    <span>{{ formatarReais(precoAtual(produto)) }}</span>
    <span v-if="produto.unidade === 'kg'"> / kg</span>
  </span>
</template>

<style scoped>
s {
  margin-right: 0.375rem;
  font-weight: 400;
  opacity: 0.75;
}
.so-leitor {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
</style>
