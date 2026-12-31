import {
  createRouter,
  createWebHistory,
  type RouteRecordRaw,
  type RouterHistory,
} from 'vue-router'
import { useAuth } from './shared/auth'
import { AREAS, NOME_PERFIL, type Perfil } from './shared/perfis'

declare module 'vue-router' {
  interface RouteMeta {
    /** Perfis com acesso. Sem `perfis`, a rota é pública (ex.: cardápio). */
    perfis?: readonly Perfil[]
    /** Login da plataforma (sem campo de loja). */
    plataforma?: boolean
  }
}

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
  {
    path: '/p/:slug',
    name: 'pedido-online',
    component: () => import('./cliente/OnlineRedirect.vue'),
    props: true,
  },
  {
    path: '/r/:slug',
    name: 'reserva',
    component: () => import('./cliente/ReservaView.vue'),
    props: true,
  },
  {
    path: '/reserva/:token',
    name: 'minha-reserva',
    component: () => import('./cliente/MinhaReservaView.vue'),
    props: true,
  },
  {
    path: '/f/:slug',
    name: 'fila',
    component: () => import('./cliente/FilaEntrarView.vue'),
    props: true,
  },
  {
    path: '/fila/:token',
    name: 'minha-fila',
    component: () => import('./cliente/FilaMinhaView.vue'),
    props: true,
  },
  {
    path: '/v/:slug',
    name: 'vale-comprar',
    component: () => import('./cliente/ValeComprarView.vue'),
    props: true,
  },
  {
    path: '/vale/:token',
    name: 'meu-vale',
    component: () => import('./cliente/ValeView.vue'),
    props: true,
  },
  {
    path: '/acompanhar/:token',
    name: 'rastreio',
    component: () => import('./cliente/RastreioView.vue'),
    props: true,
  },
  {
    path: '/entregador/:token',
    name: 'entregador',
    component: () => import('./cliente/EntregadorView.vue'),
    props: true,
  },
  {
    path: '/senhas/:token',
    name: 'senhas-tv',
    component: () => import('./senhas/SenhasView.vue'),
    props: true,
  },
  { path: '/termos', name: 'termos', component: () => import('./shared/LegalView.vue'), props: { tipo: 'termos' } },
  {
    path: '/privacidade',
    name: 'privacidade',
    component: () => import('./shared/LegalView.vue'),
    props: { tipo: 'privacidade' },
  },
  { path: '/entrar', name: 'entrar', component: () => import('./shared/EntrarView.vue') },
  {
    path: '/cadastro',
    name: 'cadastro',
    component: () => import('./shared/CadastroView.vue'),
  },
  {
    path: '/esqueci-senha',
    name: 'esqueci-senha',
    component: () => import('./shared/SenhaView.vue'),
    props: { modo: 'esqueci' },
  },
  {
    path: '/redefinir-senha',
    name: 'redefinir-senha',
    component: () => import('./shared/SenhaView.vue'),
    props: { modo: 'redefinir' },
  },
  {
    path: '/minha-senha',
    name: 'minha-senha',
    component: () => import('./shared/SenhaView.vue'),
    props: { modo: 'trocar' },
    meta: { perfis: Object.keys(NOME_PERFIL) as Perfil[] },
  },
  {
    path: '/ponto',
    name: 'ponto',
    component: () => import('./shared/PontoView.vue'),
    meta: { perfis: AREAS.painel },
  },
  {
    path: '/checklist',
    name: 'checklist',
    component: () => import('./shared/ChecklistView.vue'),
    meta: { perfis: AREAS.painel },
  },
  {
    path: '/duas-etapas',
    name: 'duas-etapas',
    component: () => import('./shared/DuasEtapasView.vue'),
    meta: { perfis: ['gerente', 'dono', 'superadmin'] },
  },
  { path: '/sem-acesso', name: 'sem-acesso', component: () => import('./shared/SemAcesso.vue') },
  {
    path: '/painel',
    name: 'painel',
    component: () => import('./painel/PainelView.vue'),
    meta: { perfis: AREAS.painel },
  },
  {
    path: '/atendente',
    component: () => import('./atendente/AtendenteView.vue'),
    meta: { perfis: AREAS.atendente },
    children: [
      { path: '', name: 'atendente', component: () => import('./atendente/MesasView.vue') },
      {
        path: 'avisos',
        name: 'atendente-avisos',
        component: () => import('./atendente/AvisosView.vue'),
      },
      {
        path: 'conta/:id',
        name: 'atendente-sessao',
        component: () => import('./atendente/SessaoView.vue'),
        props: true,
      },
      {
        path: 'reservas',
        name: 'atendente-reservas',
        component: () => import('./atendente/ReservasView.vue'),
      },
      {
        path: 'fila',
        name: 'atendente-fila',
        component: () => import('./atendente/FilaView.vue'),
      },
      {
        path: 'esgotados',
        name: 'atendente-esgotados',
        component: () => import('./painel/EsgotadosLista.vue'),
      },
      {
        path: 'lancar/:pontoId',
        name: 'atendente-lancar',
        component: () => import('./atendente/LancarView.vue'),
        props: true,
      },
    ],
  },
  {
    path: '/esgotados',
    name: 'esgotados',
    component: () => import('./painel/EsgotadosView.vue'),
    meta: { perfis: AREAS.painel },
  },
  {
    path: '/etiquetas',
    name: 'etiquetas',
    component: () => import('./painel/EtiquetasView.vue'),
    meta: { perfis: AREAS.painel },
  },
  {
    path: '/caixa',
    name: 'caixa',
    component: () => import('./caixa/CaixaView.vue'),
    meta: { perfis: AREAS.caixa },
  },
  {
    path: '/admin',
    component: () => import('./admin/AdminView.vue'),
    meta: { perfis: AREAS.admin },
    children: [
      { path: '', name: 'admin', component: () => import('./admin/AdminInicio.vue') },
      {
        path: 'historico',
        name: 'admin-historico',
        component: () => import('./admin/HistoricoView.vue'),
      },
      {
        path: 'gestao',
        name: 'admin-gestao',
        component: () => import('./admin/GestaoView.vue'),
      },
      {
        path: 'fiado',
        name: 'admin-fiado',
        component: () => import('./admin/FiadoView.vue'),
      },
      {
        path: 'vales',
        name: 'admin-vales',
        component: () => import('./admin/ValesView.vue'),
      },
      {
        path: 'cardapio',
        name: 'admin-cardapio',
        component: () => import('./admin/CardapioView.vue'),
      },
      {
        path: 'adicionais',
        name: 'admin-adicionais',
        component: () => import('./admin/AdicionaisView.vue'),
      },
      {
        path: 'pontos',
        name: 'admin-pontos',
        component: () => import('./admin/PontosView.vue'),
      },
      {
        path: 'usuarios',
        name: 'admin-usuarios',
        component: () => import('./admin/UsuariosView.vue'),
      },
      {
        path: 'relatorios',
        name: 'admin-relatorios',
        component: () => import('./admin/RelatoriosView.vue'),
      },
      {
        path: 'config',
        name: 'admin-config',
        component: () => import('./admin/ConfigView.vue'),
      },
      {
        path: 'estoque',
        name: 'admin-estoque',
        component: () => import('./admin/EstoqueView.vue'),
      },
      {
        path: 'fidelidade',
        name: 'admin-fidelidade',
        component: () => import('./admin/FidelidadeView.vue'),
      },
      {
        path: 'impressoras',
        name: 'admin-impressoras',
        component: () => import('./admin/ImpressorasView.vue'),
      },
      {
        path: 'online',
        name: 'admin-online',
        component: () => import('./admin/OnlineView.vue'),
      },
      {
        path: 'assinatura',
        name: 'admin-assinatura',
        component: () => import('./admin/AssinaturaView.vue'),
      },
      {
        path: 'vendas',
        name: 'admin-vendas',
        component: () => import('./admin/VendasView.vue'),
      },
      {
        path: 'avaliacoes',
        name: 'admin-avaliacoes',
        component: () => import('./admin/AvaliacoesView.vue'),
      },
      {
        path: 'integracoes',
        name: 'admin-integracoes',
        component: () => import('./admin/IntegracoesView.vue'),
      },
      {
        path: 'operacao',
        name: 'admin-operacao',
        component: () => import('./admin/OperacaoView.vue'),
      },
      {
        path: 'compras',
        name: 'admin-compras',
        component: () => import('./admin/ComprasView.vue'),
      },
      {
        path: 'idiomas',
        name: 'admin-idiomas',
        component: () => import('./admin/IdiomasView.vue'),
      },
      {
        path: 'filiais',
        name: 'admin-rede',
        component: () => import('./admin/RedeView.vue'),
        meta: { perfis: ['dono'] },
      },
    ],
  },
  {
    path: '/plataforma',
    name: 'plataforma',
    component: () => import('./plataforma/PlataformaView.vue'),
    meta: { perfis: AREAS.plataforma, plataforma: true },
  },
  {
    path: '/:caminho(.*)*',
    name: 'nao-encontrado',
    component: () => import('./shared/NaoEncontrado.vue'),
  },
]

export function criarRouter(history: RouterHistory = createWebHistory()) {
  const router = createRouter({ history, routes })

  router.beforeEach(async (to) => {
    const perfis = to.meta.perfis
    if (!perfis) return true

    const auth = useAuth()
    // Página recarregada: tenta recuperar a sessão pelo cookie de refresh.
    if (!auth.autenticado) await auth.renovar()
    if (!auth.autenticado) {
      return {
        name: 'entrar',
        query: { redirect: to.fullPath, ...(to.meta.plataforma ? { plataforma: '1' } : {}) },
      }
    }
    if (!perfis.includes(auth.usuario!.perfil)) return { name: 'sem-acesso' }
    return true
  })

  return router
}
