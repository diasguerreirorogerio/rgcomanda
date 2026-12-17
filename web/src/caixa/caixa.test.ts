import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { useAuth } from '@/shared/auth'
import type { PixInfo } from '@/shared/pix/pix'
import CaixaView from './CaixaView.vue'
import { diferenca, sugestoesRecebido, troco, type Conta, type Turno } from './caixa'

const normal = (t: string) => t.replace(/ /g, ' ')

describe('contas do caixa', () => {
  it('troco e diferença em centavos, sem float', () => {
    expect(troco('21.15', '50.00')).toBe('28.85')
    expect(troco('0.30', '0.10')).toBeNull()
    expect(troco('10.00', null)).toBeNull()
    expect(diferenca('73.50', '74.00')).toBe('-0.50')
    expect(diferenca('74.10', '74.00')).toBe('0.10')
  })

  it('sugere notas redondas para o valor recebido', () => {
    expect(sugestoesRecebido('21.15')).toEqual(['21.15', '25.00', '30.00', '40.00'])
    expect(sugestoesRecebido('50.00')).toEqual(['50.00', '60.00', '100.00', '200.00'])
    expect(sugestoesRecebido(null)).toEqual([])
  })
})

class WsFalso {
  onmessage = null
  onclose = null
  close() {}
}

const json = (c: unknown, status = 200) => new Response(JSON.stringify(c), { status })

const turnoAberto = (): Turno => ({
  id: 't1',
  status: 'aberto',
  aberto_em: new Date().toISOString(),
  aberto_por: 'Carla',
  fechado_em: null,
  fechado_por: null,
  valor_abertura: '100.00',
  valor_contado: null,
  diferenca: null,
  movimentos: [],
  resumo: {
    valor_abertura: '100.00',
    por_metodo: [{ metodo: 'dinheiro', nome: 'Dinheiro', total: '24.00', quantidade: 1 }],
    total_recebido: '24.00',
    sangrias: '0.00',
    suprimentos: '0.00',
    dinheiro_esperado: '124.00',
    estornados: 0,
  },
})

const item = (id: string, nome: string, total: string) => ({
  id,
  produto_id: 'p',
  nome,
  quantidade: '1.000',
  unidade: 'un' as const,
  preco_unitario: total,
  adicionais: [],
  total,
  observacao: null,
  status: 'normal',
})

let conta: Conta
let turno: Turno | null
let outros: Turno[]
let chamadas: { url: string; init: RequestInit }[]

function novaConta(): Conta {
  return {
    id: 's1',
    status: 'conta_solicitada',
    nome_cliente: null,
    pessoas: 3,
    aberta_em: new Date().toISOString(),
    fechada_em: null,
    fechada_por: null,
    subtotal: '46.50',
    taxa_servico: '4.65',
    desconto: '0.00',
    total: '51.15',
    total_pago: '0.00',
    pendente: '51.15',
    cobrar_taxa: true,
    chamados: ['conta'],
    ponto: { id: 'm1', tipo: 'mesa', identificador: 'Mesa 01' },
    pagamentos: [],
    pix_modo: null,
    pedidos: [
      {
        id: 'p1',
        numero: 1,
        status: 'entregue',
        origem: 'qr',
        total: '46.50',
        observacao: null,
        criado_em: new Date().toISOString(),
        itens: [item('i1', 'Burger', '40.00'), item('i2', 'Refri', '6.50')],
      },
    ],
  }
}

beforeEach(() => {
  setActivePinia(createPinia())
  const auth = useAuth()
  auth.token = 't'
  auth.usuario = {
    id: 'u',
    nome: 'Carla',
    email: 'c@t.br',
    perfil: 'caixa',
    loja: { id: 'l', nome: 'Padaria', slug: 'p' },
  } as never
  conta = novaConta()
  turno = turnoAberto()
  outros = []
  chamadas = []
  vi.stubGlobal('WebSocket', WsFalso)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      chamadas.push({ url, init })
      const corpo = init.body ? JSON.parse(init.body as string) : null
      if (url === '/api/caixa/turnos/atual') return json(turno)
      if (url === '/api/caixa/turnos/abertos') return json(turno ? [turno, ...outros] : outros)
      if (url === '/api/caixa/turnos/t2/fechar') {
        outros = []
        return json({ ...turnoAberto(), id: 't2', status: 'fechado' })
      }
      if (url === '/api/caixa/sessoes')
        return json(
          conta.status === 'fechada'
            ? []
            : [{ id: 's1', status: conta.status, ponto: conta.ponto, nome_cliente: null, pessoas: 3, aberta_em: conta.aberta_em, total: conta.total, total_pago: conta.total_pago, pendente: conta.pendente, parada: false }],
        )
      if (url === '/api/caixa/sessoes/s1') return json(conta)
      if (url === '/api/caixa/sessoes/s1/pagamentos') {
        const pago = (Number(conta.total_pago) + Number(corpo.valor)).toFixed(2)
        conta = { ...conta, total_pago: pago, pendente: (Number(conta.total) - Number(pago)).toFixed(2) }
        const troco = corpo.recebido ? (Number(corpo.recebido) - Number(corpo.valor)).toFixed(2) : '0.00'
        return json({ pagamento_id: 'pg', troco, conta }, 201)
      }
      if (url === '/api/caixa/sessoes/s1/pagamentos/pix') {
        const pix = {
          id: 'px1',
          metodo: 'pix_balcao',
          valor: corpo.valor,
          status: 'pendente',
          modo: conta.pix_modo,
          copia_cola: '000201...6304ABCD',
          qr_base64: 'iVBORw0KGgo=',
          expira_em: new Date(Date.now() + 600_000).toISOString(),
          pago_em: null,
          pedido_id: null,
          descricao: null,
          simulavel: false,
        } as PixInfo
        const pg = { id: 'px1', metodo: 'pix_balcao', metodo_nome: 'Pix no balcão', valor: corpo.valor, recebido: null, troco: '0.00', status: 'pendente', descricao: null, registrado_por: 'Carla', pago_em: null, motivo_estorno: null, pix }
        conta = { ...conta, pagamentos: [pg] }
        return json({ pagamento: pix, conta }, 201)
      }
      if (url === '/api/caixa/pagamentos/px1/confirmar') {
        const pg = { ...conta.pagamentos[0], status: 'pago' }
        conta = { ...conta, pagamentos: [pg], total_pago: pg.valor, pendente: (Number(conta.total) - Number(pg.valor)).toFixed(2) }
        return json(conta)
      }
      if (url === '/api/caixa/sessoes/s1/taxa') {
        conta = { ...conta, cobrar_taxa: corpo.cobrar_taxa, taxa_servico: '0.00', total: '46.50', pendente: '46.50' }
        return json(conta)
      }
      if (url.startsWith('/api/caixa/sessoes/s1/divisao?'))
        return json({ pendente: conta.pendente, partes: [{ valor: '17.05', descricao: 'Parte 1 de 3' }, { valor: '17.05', descricao: 'Parte 2 de 3' }, { valor: '17.05', descricao: 'Parte 3 de 3' }] })
      if (url === '/api/caixa/sessoes/s1/fechar') {
        conta = { ...conta, status: 'fechada' }
        return json(conta)
      }
      if (url === '/api/caixa/turnos' && init.method === 'POST') {
        turno = { ...turnoAberto(), valor_abertura: corpo.valor_abertura }
        return json(turno, 201)
      }
      if (url === '/api/caixa/turnos/t1/fechar') {
        const t = { ...turnoAberto(), status: 'fechado' as const, fechado_em: new Date().toISOString(), valor_contado: corpo.valor_contado, diferenca: '-0.50' }
        turno = null
        return json(t)
      }
      return json({})
    }),
  )
})
afterEach(() => vi.unstubAllGlobals())

async function montar() {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: CaixaView }] })
  router.push('/')
  await router.isReady()
  const w = mount(CaixaView, { global: { plugins: [router] }, attachTo: document.body })
  await flushPromises()
  return w
}

const botao = (w: Awaited<ReturnType<typeof montar>>, texto: string) =>
  w.findAll('button').find((b) => normal(b.text()).includes(texto))!

const ultimo = (url: string) => chamadas.filter((c) => c.url === url).at(-1)!
const corpoDe = (c: { init: RequestInit }) => JSON.parse(c.init.body as string)

describe('tela do caixa', () => {
  it('abre o caixa com fundo de troco', async () => {
    turno = null
    const w = await montar()
    expect(w.text()).toContain('Caixa fechado')
    await w.get('input[name=fundo]').setValue('150,00')
    await w.get('form.abrir').trigger('submit')
    await flushPromises()
    expect(corpoDe(ultimo('/api/caixa/turnos'))).toEqual({ valor_abertura: '150.00' })
    expect(w.text()).toContain('Caixa aberto')
    w.unmount()
  })

  it('recebe em dinheiro com troco e cartão, e fecha a conta', async () => {
    const w = await montar()
    await w.get('.item').trigger('click')
    await flushPromises()
    expect(normal(w.get('[data-teste=pendente]').text())).toBe('R$ 51,15')
    // Valor começa com o que falta; 30 em dinheiro recebendo 50.
    expect((w.get('input[name=valor]').element as HTMLInputElement).value).toBe('51,15')
    await w.get('input[name=valor]').setValue('30,00')
    await w.get('input[name=recebido]').setValue('50,00')
    expect(normal(w.get('.troco').text())).toContain('R$ 20,00')
    await w.get('form.pagamento').trigger('submit')
    await flushPromises()
    expect(corpoDe(ultimo('/api/caixa/sessoes/s1/pagamentos'))).toEqual({
      metodo: 'dinheiro',
      valor: '30.00',
      recebido: '50.00',
    })
    expect(normal(w.get('.troco.destaque').text())).toContain('R$ 20,00')
    // Resto no crédito.
    await w.findAll('.metodos button').find((b) => b.text().includes('Crédito'))!.trigger('click')
    expect((w.get('input[name=valor]').element as HTMLInputElement).value).toBe('21,15')
    await w.get('form.pagamento').trigger('submit')
    await flushPromises()
    expect(corpoDe(ultimo('/api/caixa/sessoes/s1/pagamentos'))).toEqual({ metodo: 'credito', valor: '21.15' })
    await botao(w, 'Fechar conta').trigger('click')
    await flushPromises()
    expect(chamadas.some((c) => c.url === '/api/caixa/sessoes/s1/fechar')).toBe(true)
    expect(normal(w.text())).toContain('Mesa 01 fechada')
    w.unmount()
  })

  it('cliente recusa a taxa de serviço', async () => {
    const w = await montar()
    await w.get('.item').trigger('click')
    await flushPromises()
    await w.get('.recusa input').setValue(true)
    await flushPromises()
    expect(corpoDe(ultimo('/api/caixa/sessoes/s1/taxa'))).toEqual({ cobrar_taxa: false })
    expect(normal(w.get('[data-teste=pendente]').text())).toBe('R$ 46,50')
    w.unmount()
  })

  it('divide por pessoas e cada parte vira um pagamento com descrição', async () => {
    const w = await montar()
    await w.get('.item').trigger('click')
    await flushPromises()
    await botao(w, 'Por pessoas').trigger('click')
    expect((w.get('.linha input').element as HTMLInputElement).value).toBe('3')
    await botao(w, 'Dividir').trigger('click')
    await flushPromises()
    expect(w.findAll('.partes button')).toHaveLength(3)
    await w.findAll('.metodos button').find((b) => b.text().includes('Pix'))!.trigger('click')
    await w.get('form.pagamento').trigger('submit')
    await flushPromises()
    expect(corpoDe(ultimo('/api/caixa/sessoes/s1/pagamentos'))).toEqual({
      metodo: 'pix_balcao',
      valor: '17.05',
      descricao: 'Parte 1 de 3',
    })
    expect(w.findAll('.partes button')).toHaveLength(2)
    w.unmount()
  })

  it('mostra os outros caixas abertos; só o gerente fecha o de outro operador', async () => {
    outros = [{ ...turnoAberto(), id: 't2', aberto_por: 'Beto' }]
    const w = await montar()
    expect(w.get('.outros').text()).toContain('Beto')
    expect(w.find('.outros button').exists()).toBe(false)
    w.unmount()
    useAuth().usuario = { ...useAuth().usuario!, perfil: 'gerente' }
    const w2 = await montar()
    await w2.get('.outros button').trigger('click')
    await w2.get('input[name=contado-outro]').setValue('80,00')
    await w2.get('form.fechar-outro').trigger('submit')
    await flushPromises()
    const c = chamadas.find((x) => x.url === '/api/caixa/turnos/t2/fechar')!
    expect(JSON.parse(c.init.body as string)).toEqual({ valor_contado: '80.00' })
    expect(w2.find('.outros').exists()).toBe(false)
    w2.unmount()
  })

  it('desconto só aparece para gerente', async () => {
    const w = await montar()
    await w.get('.item').trigger('click')
    await flushPromises()
    expect(w.findAll('button').some((b) => b.text() === 'alterar')).toBe(false)
    w.unmount()
    useAuth().usuario = { ...useAuth().usuario!, perfil: 'gerente' }
    const w2 = await montar()
    await w2.get('.item').trigger('click')
    await flushPromises()
    expect(w2.findAll('button').some((b) => b.text() === 'alterar')).toBe(true)
    w2.unmount()
  })

  it('fecha o turno mostrando a diferença antes de confirmar', async () => {
    const w = await montar()
    await botao(w, 'Fechar caixa').trigger('click')
    expect(normal(w.text())).toContain('R$ 124,00 esperados na gaveta')
    await w.get('input[name=contado]').setValue('123,50')
    expect(normal(w.get('.dif').text())).toContain('-R$ 0,50')
    expect(w.get('.dif').text()).toContain('(falta)')
    await w.get('form.fechar').trigger('submit')
    await flushPromises()
    expect(corpoDe(ultimo('/api/caixa/turnos/t1/fechar'))).toEqual({ valor_contado: '123.50' })
    expect(w.get('.relatorio').text()).toContain('Caixa fechado')
    expect(w.text()).toContain('Caixa fechado.')
    w.unmount()
  })

  it('Pix estático: gera o QR na tela e o caixa confirma ao ver no extrato', async () => {
    conta = { ...novaConta(), pix_modo: 'estatico' }
    const w = await montar()
    await w.get('.item').trigger('click')
    await flushPromises()
    await w.findAll('.metodos button').find((b) => b.text().includes('Pix'))!.trigger('click')
    expect(normal(w.get('form.pagamento button[type=submit]').text())).toContain('Gerar QR Pix de R$ 51,15')
    await w.get('form.pagamento').trigger('submit')
    await flushPromises()
    expect(corpoDe(ultimo('/api/caixa/sessoes/s1/pagamentos/pix'))).toEqual({ valor: '51.15' })
    const painel = w.get('.pix-aguardando')
    expect(painel.find('img').exists()).toBe(true)
    expect(painel.text()).toContain('Confira no extrato')
    await botao(w, 'Pix recebido').trigger('click')
    await flushPromises()
    expect(chamadas.some((c) => c.url === '/api/caixa/pagamentos/px1/confirmar')).toBe(true)
    expect(w.find('.pix-aguardando').exists()).toBe(false)
    expect(botao(w, 'Fechar conta')).toBeTruthy()
    w.unmount()
  })

  it('sem Pix configurado, Pix no balcão é só registrado', async () => {
    const w = await montar()
    await w.get('.item').trigger('click')
    await flushPromises()
    await w.findAll('.metodos button').find((b) => b.text().includes('Pix'))!.trigger('click')
    expect(normal(w.get('form.pagamento button[type=submit]').text())).toContain('Registrar R$ 51,15')
    w.unmount()
  })
})

describe('caixa: maquininha, cupom e NFC-e', () => {
  function comExtras(extra: (url: string, init: RequestInit, corpo: any) => Response | null) {
    const base = globalThis.fetch as unknown as (u: string, i?: RequestInit) => Promise<Response>
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit = {}) => {
        const r = extra(url, init, init.body ? JSON.parse(init.body as string) : null)
        if (r) {
          chamadas.push({ url, init })
          return r
        }
        return base(url, init)
      }),
    )
  }

  it('cobra na maquininha e espera a aprovação', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    conta = { ...conta, tef_modo: 'fake', tef_parcelas_max: 3 }
    let consultas = 0
    const tx = (status: string) => ({
      id: 'tx1',
      metodo: 'credito',
      valor: '51.15',
      parcelas: 2,
      status,
      nsu: status === 'aprovada' ? '123' : null,
      autorizacao: status === 'aprovada' ? 'A1' : null,
      bandeira: status === 'aprovada' ? 'VISA' : null,
      mensagem: null,
    })
    comExtras((url, _init, corpo) => {
      if (url === '/api/caixa/sessoes/s1/tef') {
        expect(corpo).toEqual({ metodo: 'credito', valor: '51.15', parcelas: 2 })
        return json({ ...tx('pendente'), conta }, 201)
      }
      if (url === '/api/caixa/tef/tx1') {
        consultas += 1
        if (consultas < 2) return json({ ...tx('processando'), conta })
        conta = { ...conta, total_pago: '51.15', pendente: '0.00' }
        return json({ ...tx('aprovada'), conta })
      }
      return null
    })
    const w = await montar()
    await w.get('.item').trigger('click')
    await flushPromises()
    await w.findAll('.metodos button').find((b) => b.text().includes('Crédito'))!.trigger('click')
    await w.get('select').setValue('2')
    await botao(w, 'Cobrar na maquininha').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('Aguardando a maquininha')
    await vi.advanceTimersByTimeAsync(3200)
    await flushPromises()
    expect(normal(w.text())).toContain('Aprovado VISA')
    expect(normal(w.get('[data-teste=pendente]').text())).toBe('R$ 0,00')
    vi.useRealTimers()
    w.unmount()
  })

  it('sem maquininha ligada, cartão continua só registrado', async () => {
    const w = await montar()
    await w.get('.item').trigger('click')
    await flushPromises()
    await w.findAll('.metodos button').find((b) => b.text().includes('Débito'))!.trigger('click')
    expect(w.text()).not.toContain('Cobrar na maquininha')
    expect(w.text()).toContain('Passe o cartão na maquininha')
    w.unmount()
  })

  it('aplica cupom na conta', async () => {
    comExtras((url, init, corpo) => {
      if (url === '/api/caixa/sessoes/s1/cupom' && init.method === 'POST') {
        expect(corpo).toEqual({ codigo: 'DEZ' })
        conta = { ...conta, cupom_codigo: 'DEZ', cupom_desconto: '4.65', total: '46.50', pendente: '46.50' }
        return json(conta)
      }
      return null
    })
    const w = await montar()
    await w.get('.item').trigger('click')
    await flushPromises()
    await w.get('form.cupom input').setValue('DEZ')
    await w.get('form.cupom').trigger('submit')
    await flushPromises()
    expect(normal(w.text())).toContain('Cupom DEZ')
    expect(normal(w.get('[data-teste=pendente]').text())).toBe('R$ 46,50')
    w.unmount()
  })

  it('conta fechada com NFC-e ligada mostra a nota e tenta de novo', async () => {
    conta = {
      ...conta,
      status: 'fechada',
      total_pago: '51.15',
      pendente: '0.00',
      nfce_ativa: true,
      nfce: { id: 'n1', status: 'erro', ambiente: 'homologacao', valor: '51.15', numero: null, serie: 1, chave: null, url_danfe: null, mensagem: 'ApiNotas fora do ar' },
    }
    comExtras((url) => {
      if (url === '/api/caixa/sessoes/s1/nfce') {
        conta = { ...conta, nfce: { ...conta.nfce!, status: 'autorizada', numero: 15, mensagem: null } }
        return json(conta)
      }
      return null
    })
    const { default: ContaCaixa } = await import('./ContaCaixa.vue')
    const w = mount(ContaCaixa, { props: { conta, turnoAberto: true, nomeLoja: 'Padaria' } })
    expect(w.text()).toContain('Erro ao emitir')
    expect(w.text()).toContain('ApiNotas fora do ar')
    await botao(w as never, 'Tentar emitir de novo').trigger('click')
    await flushPromises()
    await w.setProps({ conta: w.emitted('atualizada')![0][0] as Conta })
    expect(w.text()).toContain('Autorizada')
    expect(w.text()).toContain('nº 15')
  })
})
