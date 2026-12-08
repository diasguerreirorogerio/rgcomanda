import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'

/**
 * Todas as áreas são carregadas sob demanda (code splitting por rota), para
 * que o cardápio do cliente não carregue código de painel, caixa ou admin.
 */
export const routes: RouteRecordRaw[] = [
  { path: '/', name: 'inicio', component: () => import('./shared/InicioView.vue') },
  {
    path: '/m/:token',
    name: 'cliente',
    component: () => import('./cliente/ClienteView.vue'),
    props: true,
  },
  { path: '/painel', name: 'painel', component: () => import('./painel/PainelView.vue') },
  { path: '/atendente', name: 'atendente', component: () => import('./atendente/AtendenteView.vue') },
  { path: '/caixa', name: 'caixa', component: () => import('./caixa/CaixaView.vue') },
  { path: '/admin', name: 'admin', component: () => import('./admin/AdminView.vue') },
  {
    path: '/plataforma',
    name: 'plataforma',
    component: () => import('./plataforma/PlataformaView.vue'),
  },
  {
    path: '/:caminho(.*)*',
    name: 'nao-encontrado',
    component: () => import('./shared/NaoEncontrado.vue'),
  },
]

export function criarRouter(history = createWebHistory()) {
  return createRouter({ history, routes })
}
