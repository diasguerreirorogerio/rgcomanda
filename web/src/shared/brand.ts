/**
 * Identidade do produto. Único lugar com nome, empresa, cores e logo do
 * RG Comanda no front: nada de texto de marca espalhado pelas telas.
 */
export const BRAND = {
  produto: 'RG Comanda',
  empresa: 'RG Connect',
  logo: '/icone.svg',
  /** Mesma paleta do painel do RG Connect (ver shared/estilo.css). */
  cores: {
    primaria: '#1F6FEB',
    primariaEscura: '#1858C4',
    fundo: '#FFFFFF',
    fundoSuave: '#F4F6F9',
    texto: '#1D2433',
  },
} as const

export const RODAPE = `${BRAND.produto} · uma solução ${BRAND.empresa}`
