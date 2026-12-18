<script setup lang="ts">
/** Promoções, cupons e combos. */
import { onMounted, ref } from 'vue'
import { api } from '@/shared/api'
import CombosCard from './vendas/CombosCard.vue'
import CuponsCard from './vendas/CuponsCard.vue'
import PromocoesCard from './vendas/PromocoesCard.vue'
import type { CategoriaSimples, ProdutoSimples } from './vendas/tipos'

const produtos = ref<ProdutoSimples[]>([])
const categorias = ref<CategoriaSimples[]>([])
const carregado = ref(false)

onMounted(async () => {
  try {
    ;[produtos.value, categorias.value] = await Promise.all([
      api<ProdutoSimples[]>('/admin/produtos'),
      api<CategoriaSimples[]>('/admin/categorias'),
    ])
  } finally {
    carregado.value = true
  }
})
</script>

<template>
  <div class="admin-cartoes">
    <h2>Promoções, cupons e combos</h2>
    <template v-if="carregado">
      <PromocoesCard :produtos="produtos" :categorias="categorias" />
      <CuponsCard />
      <CombosCard :produtos="produtos" />
    </template>
  </div>
</template>
