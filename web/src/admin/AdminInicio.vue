<script setup lang="ts">
import HojeCard from './HojeCard.vue'
import RecadoCard from './RecadoCard.vue'
import ChecklistCard from './ChecklistCard.vue'
</script>

<template>
  <HojeCard />
  <RecadoCard />
  <ChecklistCard />
  <h2>Administração da loja</h2>
  <ul class="atalhos">
    <li><RouterLink :to="{ name: 'admin-cardapio' }">Cardápio</RouterLink>: categorias, produtos e fotos.</li>
    <li><RouterLink :to="{ name: 'admin-adicionais' }">Adicionais</RouterLink>: escolhas como "Ponto da carne" e "Extras".</li>
    <li><RouterLink :to="{ name: 'admin-pontos' }">Mesas e QR</RouterLink>: pontos de atendimento e impressão dos QR Codes.</li>
    <li><RouterLink :to="{ name: 'admin-usuarios' }">Usuários</RouterLink>: equipe e perfis.</li>
    <li><RouterLink :to="{ name: 'admin-relatorios' }">Relatórios</RouterLink>: vendas, produtos mais vendidos, ticket médio, tempo de preparo e cancelamentos, com CSV.</li>
    <li><RouterLink :to="{ name: 'admin-historico' }">Histórico</RouterLink>: quem cancelou, estornou, deu desconto ou mudou preço.</li>
    <li><RouterLink :to="{ name: 'admin-estoque' }">Estoque</RouterLink>: insumos, entradas, ficha técnica e produto esgotado sozinho.</li>
    <li><RouterLink :to="{ name: 'admin-fidelidade' }">Fidelidade</RouterLink>: cashback pelo celular, usado como desconto no caixa.</li>
    <li><RouterLink :to="{ name: 'admin-online' }">Pedido online</RouterLink>: retirada e entrega pelo link da loja, com taxa por bairro.</li>
    <li><RouterLink :to="{ name: 'admin-impressoras' }">Impressoras</RouterLink>: impressão térmica direta, por setor, sem abrir o navegador.</li>
    <li><RouterLink :to="{ name: 'admin-config' }">Configurações e Pix</RouterLink>: horário, taxa, confirmação de pedidos e recebimento por Pix.</li>
  </ul>
</template>

<style scoped>
.atalhos {
  display: grid;
  gap: 0.75rem;
  padding-left: 1.25rem;
}
</style>
