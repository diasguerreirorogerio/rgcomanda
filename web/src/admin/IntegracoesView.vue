<script setup lang="ts">
import CartaoCard from './integracoes/CartaoCard.vue'
import FiscalCard from './integracoes/FiscalCard.vue'
import IfoodCard from './integracoes/IfoodCard.vue'
import SenhasCard from './integracoes/SenhasCard.vue'
import TefCard from './integracoes/TefCard.vue'
import WhatsappCard from './integracoes/WhatsappCard.vue'
</script>

<template>
  <div class="admin-cartoes">
    <h2>Integrações</h2>
    <FiscalCard />
    <TefCard />
    <CartaoCard />
    <SenhasCard />
    <WhatsappCard />
    <IfoodCard />
  </div>
</template>
