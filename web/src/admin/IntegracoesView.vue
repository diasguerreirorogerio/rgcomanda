<script setup lang="ts">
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
    <SenhasCard />
    <WhatsappCard />
    <IfoodCard />
  </div>
</template>
