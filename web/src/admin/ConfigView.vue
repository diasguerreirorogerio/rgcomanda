<script setup lang="ts">
/**
 * Configurações da loja e do Pix. Segredos do PSP nunca voltam do servidor:
 * a tela só mostra se já estão preenchidos; deixar o campo vazio mantém o valor.
 */
import { computed, onMounted, ref } from 'vue'
import { api, ErroApi } from '@/shared/api'
import { useAuth } from '@/shared/auth'
import { paraDecimal, paraTexto } from '@/shared/dinheiro'
import { isoLocal } from './gestao/util'
import HorariosEspeciais from './HorariosEspeciais.vue'
import {
  DIAS,
  gravarEspeciais,
  gravarExtras,
  lerEspeciais,
  lerExtras,
  type DiaEspecial,
  type DiaEspecialApi,
  type Horario,
  type HorarioApi,
} from './horarios'

interface Config {
  exigir_pagamento_antecipado: boolean
  aceitar_pagar_no_caixa: boolean
  taxa_servico_pct: string
  comissao_pct?: string
  exigir_confirmacao_primeiro_pedido: boolean
  fechar_conta_paga_auto: boolean
  sem_preparo_ja_entregue: boolean
  cozinha_alerta_amarelo_min: number
  cozinha_alerta_vermelho_min: number
  sessao_inatividade_horas: number
  horario_funcionamento: { inicio: string; fim: string; dias?: number[] | null } | null
  horarios_extras?: HorarioApi[]
  dias_especiais?: DiaEspecialApi[]
  mensagem_boas_vindas: string
  wifi_nome?: string
  wifi_senha?: string
  couvert_valor?: string
  consumacao_minima_valor?: string
  meta_dia?: string
  mostrar_tempo_preparo?: boolean
  mostrar_mais_pedidos?: boolean
  max_unidades_pedido?: number
  limite_gaveta?: string
  desconto_max_gerente_pct?: string
  google_avaliacao_url?: string
  google_avaliacao_nota_minima?: number
  pix_ativo: boolean
}

interface ConfigPix {
  modo: 'desligado' | 'estatico' | 'psp'
  psp: 'fake' | 'efi'
  chave: string
  nome_recebedor: string
  cidade: string
  credenciais: Record<string, boolean | string | null>
  url_webhook: string | null
  psps: { id: string; nome: string }[]
  ativo: boolean
}

interface Teste {
  ok: boolean
  mensagem: string
  copia_cola?: string
  qr_base64?: string
}

const cfg = ref<Config | null>(null)
const pix = ref<ConfigPix | null>(null)
const erro = ref('')
const okGeral = ref('')
const okPix = ref('')
const salvando = ref(false)
const taxaTexto = ref('')
const comissaoTexto = ref('')
const couvertTexto = ref('')
const consumacaoTexto = ref('')
const metaTexto = ref('')
const gavetaTexto = ref('')
const descontoTexto = ref('')
const auth = useAuth()
const dono = computed(() => auth.usuario?.perfil === 'dono')
const temHorario = ref(false)
const horario = ref({ inicio: '07:00', fim: '22:00', dias: [0, 1, 2, 3, 4, 5, 6] as number[] })
const extras = ref<Horario[]>([])
const especiais = ref<DiaEspecial[]>([])
const segredos = ref<Record<string, string>>({})
const sandbox = ref(false)
const teste = ref<Teste | null>(null)

const efi = computed(() => pix.value?.modo === 'psp' && pix.value.psp === 'efi')

function mensagem(e: unknown): string {
  if (e instanceof ErroApi) {
    const campos = (e.detalhes?.campos ?? []) as { campo: string; mensagem: string }[]
    if (campos.length) return campos.map((c) => `${c.campo}: ${c.mensagem}`).join('; ')
    return e.message
  }
  return 'Algo deu errado. Tente novamente.'
}

function aplicar(c: Config): void {
  cfg.value = c
  taxaTexto.value = paraTexto(c.taxa_servico_pct)
  comissaoTexto.value = paraTexto(c.comissao_pct ?? '0')
  couvertTexto.value = paraTexto(c.couvert_valor ?? '0')
  consumacaoTexto.value = paraTexto(c.consumacao_minima_valor ?? '0')
  metaTexto.value = paraTexto(c.meta_dia ?? '0')
  gavetaTexto.value = paraTexto(c.limite_gaveta ?? '0')
  descontoTexto.value = paraTexto(c.desconto_max_gerente_pct ?? '100')
  extras.value = lerExtras(c.horarios_extras)
  especiais.value = lerEspeciais(c.dias_especiais, isoLocal(new Date()))
  temHorario.value = !!c.horario_funcionamento
  if (c.horario_funcionamento) {
    horario.value = {
      inicio: c.horario_funcionamento.inicio,
      fim: c.horario_funcionamento.fim,
      dias: c.horario_funcionamento.dias ?? [0, 1, 2, 3, 4, 5, 6],
    }
  }
}

function aplicarPix(p: ConfigPix): void {
  pix.value = p
  segredos.value = {}
  sandbox.value = p.credenciais.sandbox === true
}

async function carregar(): Promise<void> {
  try {
    const [c, p] = await Promise.all([api<Config>('/admin/config'), api<ConfigPix>('/admin/pix')])
    aplicar(c)
    aplicarPix(p)
  } catch (e) {
    erro.value = mensagem(e)
  }
}

async function salvarGeral(): Promise<void> {
  if (!cfg.value) return
  erro.value = ''
  okGeral.value = ''
  const taxa = paraDecimal(taxaTexto.value || '0')
  if (taxa === null) {
    erro.value = 'Taxa de serviço inválida.'
    return
  }
  const comissao = paraDecimal(comissaoTexto.value || '0')
  if (comissao === null) {
    erro.value = 'Comissão inválida.'
    return
  }
  const couvert = paraDecimal(couvertTexto.value || '0')
  const consumacao = paraDecimal(consumacaoTexto.value || '0')
  if (couvert === null || consumacao === null) {
    erro.value = 'Couvert ou consumação mínima inválidos.'
    return
  }
  const meta = paraDecimal(metaTexto.value || '0')
  if (meta === null) {
    erro.value = 'Meta do dia inválida.'
    return
  }
  const desconto = paraDecimal(descontoTexto.value || '0')
  if (desconto === null) {
    erro.value = 'Limite de desconto inválido.'
    return
  }
  const gaveta = paraDecimal(gavetaTexto.value || '0')
  if (gaveta === null) {
    erro.value = 'Limite da gaveta inválido.'
    return
  }
  if (temHorario.value && [horario.value, ...extras.value].some((h) => !h.dias.length)) {
    erro.value = 'Marque pelo menos um dia em cada horário.'
    return
  }
  salvando.value = true
  try {
    const { pix_ativo: _, ...resto } = cfg.value
    const dias = horario.value.dias.length === 7 ? null : [...horario.value.dias].sort()
    const r = await api<Config>('/admin/config', {
      method: 'PUT',
      json: {
        ...resto,
        taxa_servico_pct: taxa,
        comissao_pct: comissao,
        couvert_valor: couvert,
        consumacao_minima_valor: consumacao,
        meta_dia: meta,
        limite_gaveta: gaveta,
        desconto_max_gerente_pct: desconto,
        google_avaliacao_url: (cfg.value.google_avaliacao_url ?? '').trim(),
        horario_funcionamento: temHorario.value
          ? { inicio: horario.value.inicio, fim: horario.value.fim, dias }
          : null,
        horarios_extras: temHorario.value ? gravarExtras(extras.value) : [],
        dias_especiais: gravarEspeciais(especiais.value),
      },
    })
    aplicar(r)
    okGeral.value = 'Configurações salvas.'
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    salvando.value = false
  }
}

async function salvarPix(): Promise<void> {
  if (!pix.value) return
  erro.value = ''
  okPix.value = ''
  teste.value = null
  salvando.value = true
  try {
    const credenciais: Record<string, string | boolean> = { ...segredos.value }
    if (efi.value) credenciais.sandbox = sandbox.value
    const r = await api<ConfigPix>('/admin/pix', {
      method: 'PUT',
      json: {
        modo: pix.value.modo,
        psp: pix.value.psp,
        chave: pix.value.chave,
        nome_recebedor: pix.value.nome_recebedor,
        cidade: pix.value.cidade,
        credenciais,
      },
    })
    aplicarPix(r)
    okPix.value = 'Pix salvo.'
    if (cfg.value) cfg.value.pix_ativo = r.ativo
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    salvando.value = false
  }
}

async function enviarCertificado(ev: Event): Promise<void> {
  const arquivo = (ev.target as HTMLInputElement).files?.[0]
  if (!arquivo) return
  const bytes = new Uint8Array(await arquivo.arrayBuffer())
  let bin = ''
  for (const b of bytes) bin += String.fromCharCode(b)
  segredos.value = { ...segredos.value, certificado: btoa(bin) }
}

async function testar(): Promise<void> {
  erro.value = ''
  teste.value = null
  salvando.value = true
  try {
    teste.value = await api<Teste>('/admin/pix/testar', { method: 'POST' })
  } catch (e) {
    erro.value = mensagem(e)
  } finally {
    salvando.value = false
  }
}

onMounted(carregar)
</script>

<template>
  <h2>Configurações</h2>
  <p v-if="erro" class="erro" role="alert">⚠ {{ erro }}</p>

  <form v-if="cfg" class="bloco" @submit.prevent="salvarGeral">
    <h3>Pedidos e conta</h3>
    <label class="marca">
      <input v-model="cfg.exigir_confirmacao_primeiro_pedido" type="checkbox" />
      Atendente confirma o primeiro pedido de cada mesa (evita pedido falso por foto do QR)
    </label>
    <label class="marca">
      <input v-model="cfg.exigir_pagamento_antecipado" type="checkbox" />
      Cliente paga com Pix antes do pedido ir para a cozinha
    </label>
    <p v-if="cfg.exigir_pagamento_antecipado && !cfg.pix_ativo" class="aviso">
      Configure o Pix abaixo: sem ele, os pedidos vão direto para a cozinha.
    </p>
    <label class="marca">
      <input v-model="cfg.aceitar_pagar_no_caixa" type="checkbox" />
      Cliente pode escolher "vou pagar no caixa"
    </label>
    <label class="marca">
      <input v-model="cfg.fechar_conta_paga_auto" type="checkbox" />
      Fechar a conta sozinha quando estiver toda paga e entregue (a mesa fica livre sem passar
      no caixa)
    </label>
    <label class="marca">
      <input v-model="cfg.sem_preparo_ja_entregue" type="checkbox" />
      Pedido só com itens sem preparo (ex.: bebida em lata) já sai como entregue, sem o garçom
      marcar
    </label>
    <div class="grade">
      <label>
        Maior desconto do gerente (% da conta)
        <input
          v-model="descontoTexto"
          inputmode="decimal"
          name="desconto-gerente"
          :readonly="!dono"
        />
        <small>100 = sem limite. O dono não tem limite, e só ele muda este valor.</small>
      </label>
      <label>
        Avisar o caixa quando a gaveta passar de (R$)
        <input v-model="gavetaTexto" inputmode="decimal" name="limite-gaveta" />
        <small>0 = sem aviso. O caixa vê quanto retirar para voltar ao fundo de troco.</small>
      </label>
      <label>
        Meta de vendas do dia (R$)
        <input v-model="metaTexto" inputmode="decimal" name="meta" />
        <small>Aparece no início da administração. Zero desliga.</small>
      </label>
      <label>
        Taxa de serviço (%)
        <input v-model="taxaTexto" inputmode="decimal" name="taxa" />
      </label>
      <label>
        Comissão do garçom (%)
        <input v-model="comissaoTexto" inputmode="decimal" name="comissao" />
        <small>Vale para quem não tem percentual próprio em Usuários.</small>
      </label>
      <label>
        Couvert artístico por pessoa (R$)
        <input v-model="couvertTexto" inputmode="decimal" name="couvert" />
        <small>Só em mesa. Zero desliga. O caixa pode tirar da conta.</small>
      </label>
      <label>
        Consumação mínima por pessoa (R$)
        <input v-model="consumacaoTexto" inputmode="decimal" name="consumacao" />
        <small>Só em mesa. A conta completa o que faltar.</small>
      </label>
      <label>
        Cozinha: alerta amarelo (min)
        <input v-model.number="cfg.cozinha_alerta_amarelo_min" type="number" min="1" max="240" />
      </label>
      <label>
        Cozinha: alerta vermelho (min)
        <input v-model.number="cfg.cozinha_alerta_vermelho_min" type="number" min="1" max="480" />
      </label>
      <label>
        Mesa parada encerra após (horas)
        <input v-model.number="cfg.sessao_inatividade_horas" type="number" min="1" max="72" />
      </label>
    </div>

    <h3>Atendimento</h3>
    <label class="marca">
      <input v-model="temHorario" type="checkbox" />
      Receber pedidos só no horário de funcionamento
    </label>
    <div v-if="temHorario" class="grade">
      <label>Abre <input v-model="horario.inicio" type="time" required /></label>
      <label>Fecha <input v-model="horario.fim" type="time" required /></label>
      <fieldset class="dias">
        <legend>Dias</legend>
        <label v-for="(d, i) in DIAS" :key="d">
          <input v-model="horario.dias" type="checkbox" :value="i" /> {{ d }}
        </label>
      </fieldset>
    </div>
    <HorariosEspeciais
      v-model:extras="extras"
      v-model:especiais="especiais"
      :tem-horario="temHorario"
    />
    <label class="marca">
      <input v-model="cfg.mostrar_tempo_preparo" type="checkbox" name="tempo-preparo" />
      Mostrar ao cliente o tempo de preparo estimado (calculado pelos últimos pedidos marcados como
      prontos na cozinha)
    </label>
    <label class="marca">
      <input v-model="cfg.mostrar_mais_pedidos" type="checkbox" name="mais-pedidos" />
      Mostrar "Mais pedidos" no cardápio (calculado pelos pedidos dos últimos 30 dias)
    </label>
    <label>
      Máximo de unidades do mesmo produto por pedido do cliente
      <input v-model.number="cfg.max_unidades_pedido" type="number" min="0" max="99" name="max-unidades" />
      <small>0 = sem limite. Evita engano e trote. A equipe não tem limite.</small>
    </label>
    <label>
      Mensagem de boas-vindas no cardápio
      <textarea v-model="cfg.mensagem_boas_vindas" maxlength="280" rows="2" />
    </label>
    <label>
      Nome do Wi-Fi para clientes
      <input v-model="cfg.wifi_nome" maxlength="32" name="wifi-nome" autocomplete="off" />
    </label>
    <label>
      Senha do Wi-Fi
      <input v-model="cfg.wifi_senha" maxlength="63" name="wifi-senha" autocomplete="off" />
      <small>
        Aparece no cardápio de quem abre o QR da mesa ou do balcão. Use uma rede só para clientes.
      </small>
    </label>
    <label>
      Link de avaliação no Google
      <input
        v-model="cfg.google_avaliacao_url"
        type="url"
        maxlength="300"
        name="google"
        placeholder="https://g.page/r/.../review"
      />
      <small>Depois de uma nota boa, o cliente vê um botão para avaliar a loja no Google.</small>
    </label>
    <label>
      Nota mínima para o convite
      <input
        v-model.number="cfg.google_avaliacao_nota_minima"
        type="number"
        min="1"
        max="5"
        name="nota-google"
      />
      <small>Estrelas a partir das quais o botão aparece (5 = só nota máxima).</small>
    </label>
    <div class="acoes">
      <button type="submit" class="primario" :disabled="salvando">Salvar configurações</button>
      <span v-if="okGeral" class="ok" role="status">✓ {{ okGeral }}</span>
    </div>
  </form>

  <form v-if="pix" class="bloco" @submit.prevent="salvarPix">
    <h3>Pix</h3>
    <fieldset class="modos">
      <legend>Como a loja recebe Pix pelo sistema</legend>
      <label class="marca">
        <input v-model="pix.modo" type="radio" value="desligado" />
        <span><strong>Desligado</strong>: o caixa só registra Pix recebidos por fora.</span>
      </label>
      <label class="marca">
        <input v-model="pix.modo" type="radio" value="estatico" />
        <span>
          <strong>QR com a chave da loja</strong>: sem banco integrado. O caixa confere o extrato e
          confirma cada Pix à mão.
        </span>
      </label>
      <label class="marca">
        <input v-model="pix.modo" type="radio" value="psp" />
        <span>
          <strong>Banco integrado</strong>: cobrança com confirmação automática (recomendado).
        </span>
      </label>
    </fieldset>

    <template v-if="pix.modo !== 'desligado'">
      <div class="grade">
        <label v-if="pix.modo === 'psp'">
          Banco (PSP)
          <select v-model="pix.psp">
            <option v-for="p in pix.psps" :key="p.id" :value="p.id">{{ p.nome }}</option>
          </select>
        </label>
        <label>
          Chave Pix da loja
          <input v-model="pix.chave" name="chave" maxlength="77" autocomplete="off" />
        </label>
        <template v-if="pix.modo === 'estatico'">
          <label>
            Nome do recebedor
            <input v-model="pix.nome_recebedor" maxlength="25" placeholder="Como no banco" />
          </label>
          <label>
            Cidade
            <input v-model="pix.cidade" maxlength="15" />
          </label>
        </template>
      </div>
      <p v-if="pix.modo === 'psp' && pix.psp === 'fake'" class="aviso">
        PSP de teste: nenhum dinheiro de verdade. Use só para conhecer o sistema.
      </p>

      <div v-if="efi" class="grade">
        <label>
          Client ID
          <input
            v-model="segredos.client_id"
            autocomplete="off"
            :placeholder="pix.credenciais.client_id ? '•••••• (gravado)' : ''"
          />
        </label>
        <label>
          Client Secret
          <input
            v-model="segredos.client_secret"
            type="password"
            autocomplete="new-password"
            :placeholder="pix.credenciais.client_secret ? '•••••• (gravado)' : ''"
          />
        </label>
        <label>
          Certificado (.p12)
          <input type="file" accept=".p12,.pfx" @change="enviarCertificado" />
          <small v-if="pix.credenciais.certificado && !segredos.certificado">Já enviado.</small>
        </label>
        <label>
          Senha do certificado (se houver)
          <input
            v-model="segredos.senha_certificado"
            type="password"
            autocomplete="new-password"
            :placeholder="pix.credenciais.senha_certificado ? '•••••• (gravada)' : ''"
          />
        </label>
        <label class="marca"><input v-model="sandbox" type="checkbox" /> Ambiente de homologação</label>
      </div>
      <p class="dica">As credenciais são gravadas cifradas e nunca aparecem de novo nesta tela.</p>
      <p v-if="pix.url_webhook" class="dica">
        Endereço de aviso (webhook): <code>{{ pix.url_webhook }}</code>
      </p>
    </template>

    <div class="acoes">
      <button type="submit" class="primario" :disabled="salvando">Salvar Pix</button>
      <button v-if="pix.ativo" type="button" :disabled="salvando" @click="testar">Testar</button>
      <span v-if="okPix" class="ok" role="status">✓ {{ okPix }}</span>
    </div>
    <div v-if="teste" class="teste" :class="{ falhou: !teste.ok }" role="status">
      <p>{{ teste.ok ? '✓' : '⚠' }} {{ teste.mensagem }}</p>
      <img
        v-if="teste.qr_base64"
        :src="`data:image/png;base64,${teste.qr_base64}`"
        alt="QR Pix de teste de R$ 0,01"
        width="180"
        height="180"
      />
    </div>
  </form>
</template>

<style scoped>
.bloco {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  max-width: 760px;
  margin-bottom: 2rem;
}
h3 {
  margin: 0.5rem 0 0;
}
label {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.marca {
  flex-direction: row;
  align-items: flex-start;
  gap: 0.5rem;
  min-height: var(--toque-min);
}
.marca input {
  margin-top: 0.25rem;
}
.grade {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 0.75rem;
  align-items: end;
}
fieldset {
  border: 1px solid var(--cor-borda);
  border-radius: var(--raio);
}
.dias {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  grid-column: 1 / -1;
}
.dias label {
  flex-direction: row;
  align-items: center;
}
.acoes {
  display: flex;
  gap: 0.75rem;
  align-items: center;
}
.ok {
  color: var(--cor-sucesso);
}
.erro {
  color: var(--cor-erro);
}
.aviso {
  background: var(--cor-aviso-fundo);
  color: var(--cor-aviso);
  padding: 0.5rem 0.75rem;
  border-radius: var(--raio);
  margin: 0;
}
.dica {
  color: var(--cor-texto-suave);
  font-size: 0.875rem;
  margin: 0;
}
code {
  word-break: break-all;
}
.teste {
  border: 1px solid var(--cor-sucesso);
  border-radius: var(--raio);
  padding: 0.75rem;
}
.teste.falhou {
  border-color: var(--cor-erro);
}
</style>
