/** Cliente HTTP da API. Erros seguem o formato {erro, mensagem, detalhes}. */

export class ErroApi extends Error {
  constructor(
    public readonly status: number,
    public readonly codigo: string,
    mensagem: string,
    public readonly detalhes: Record<string, unknown> = {},
  ) {
    super(mensagem)
    this.name = 'ErroApi'
  }
}

const BASE = '/api'

interface GanchosAuth {
  /** Access token atual (ou null). */
  token: () => string | null
  /** Tenta renovar o access token pelo cookie de refresh. */
  renovar: () => Promise<boolean>
}

let ganchos: GanchosAuth | null = null

/** Liga o cliente HTTP à store de autenticação (feito em main.ts). */
export function configurarAuth(g: GanchosAuth | null): void {
  ganchos = g
}

export interface OpcoesApi extends RequestInit {
  /** Corpo enviado como JSON (tem precedência sobre `body`). */
  json?: unknown
}

export async function api<T>(caminho: string, opcoes: OpcoesApi = {}): Promise<T> {
  let resp = await requisitar(caminho, opcoes)
  // Access token vencido: renova uma vez e repete. Rotas de auth não entram.
  if (resp.status === 401 && ganchos && ganchos.token() && !caminho.startsWith('/auth/')) {
    if (await ganchos.renovar()) resp = await requisitar(caminho, opcoes)
  }
  return interpretar<T>(resp)
}

/** Baixa um arquivo autenticado (PDF, PNG). Erros seguem o mesmo formato. */
export async function apiArquivo(caminho: string): Promise<Blob> {
  const opcoes: OpcoesApi = { headers: { Accept: '*/*' } }
  let resp = await requisitar(caminho, opcoes)
  if (resp.status === 401 && ganchos && ganchos.token()) {
    if (await ganchos.renovar()) resp = await requisitar(caminho, opcoes)
  }
  if (!resp.ok) return interpretar<Blob>(resp)
  return resp.blob()
}

async function requisitar(caminho: string, opcoes: OpcoesApi): Promise<Response> {
  const { json, headers, body, ...resto } = opcoes
  const h: Record<string, string> = { Accept: 'application/json' }
  if (json !== undefined) h['Content-Type'] = 'application/json'
  const token = ganchos?.token()
  if (token) h.Authorization = `Bearer ${token}`
  try {
    return await fetch(`${BASE}${caminho}`, {
      credentials: 'include',
      ...resto,
      headers: { ...h, ...(headers as Record<string, string> | undefined) },
      body: json !== undefined ? JSON.stringify(json) : body,
    })
  } catch {
    throw new ErroApi(0, 'sem_conexao', 'Sem conexão com o servidor. Verifique sua internet.')
  }
}

async function interpretar<T>(resp: Response): Promise<T> {
  const texto = await resp.text()
  const corpo = texto ? safeJson(texto) : null
  if (!resp.ok) {
    const c = (corpo ?? {}) as { erro?: string; mensagem?: string; detalhes?: Record<string, unknown> }
    throw new ErroApi(
      resp.status,
      c.erro ?? 'erro_http',
      c.mensagem ?? 'Ocorreu um erro. Tente novamente.',
      c.detalhes ?? {},
    )
  }
  return corpo as T
}

function safeJson(texto: string): unknown {
  try {
    return JSON.parse(texto)
  } catch {
    return null
  }
}
