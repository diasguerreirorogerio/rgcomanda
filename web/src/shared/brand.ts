/**
 * Identidade do produto. Único lugar com nome, empresa, cores e logo do
 * RG Comanda no front: nada de texto de marca espalhado pelas telas.
 */
export const BRAND = {
  produto: 'RG Comanda',
  empresa: 'RG Connect',
  logo: '/icone.svg',
  cores: {
    primaria: '#C2410C',
    primariaEscura: '#9A3412',
    fundo: '#FFFFFF',
    texto: '#1C1917',
  },
} as const

export const RODAPE = `${BRAND.produto} · uma solução ${BRAND.empresa}`
