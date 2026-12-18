<script setup lang="ts">
/** Link de divulgação `/p/<slug>`: descobre o ponto online da loja e abre o cardápio. */
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ErroApi } from '@/shared/api'

const props = defineProps<{ slug: string }>()
const router = useRouter()
const route = useRoute()
const erro = ref<string | null>(null)

onMounted(async () => {
  try {
    const r = await api<{ qr_token: string }>(
      `/publico/lojas/${encodeURIComponent(props.slug)}/online`,
    )
    // Mantém a query (ex.: `?pagamento=` na volta do cartão).
    await router.replace({ name: 'cliente', params: { token: r.qr_token }, query: route.query })
  } catch (e) {
    erro.value =
      e instanceof ErroApi && e.status === 404
        ? 'Esta loja não está recebendo pedidos online agora.'
        : 'Não foi possível abrir a loja. Verifique a conexão e tente de novo.'
  }
})
</script>

<template>
  <main class="centro">
    <p v-if="erro" role="alert">{{ erro }}</p>
    <p v-else role="status">Abrindo a loja…</p>
  </main>
</template>

<style scoped>
.centro {
  min-height: 60dvh;
  display: grid;
  place-items: center;
  padding: 1.5rem;
  text-align: center;
}
</style>
