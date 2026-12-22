/**
 * Versão (commit) desta build, gravada pelo Dockerfile do web. Aparece no
 * rodapé das áreas internas para dar para conferir, no próprio celular ou
 * computador, se a tela já é a da última atualização. Vazio fora da imagem
 * Docker (npm run dev) e "dev" numa build sem versão.
 */
export const VERSAO: string = (import.meta.env.VITE_VERSAO ?? '').trim()

/** Texto do rodapé: só quando há uma versão de verdade. */
export function textoVersao(versao: string = VERSAO): string {
  return versao && versao !== 'dev' ? `versão ${versao}` : ''
}
