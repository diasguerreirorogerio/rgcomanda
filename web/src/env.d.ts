/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Commit da build, passado pelo Dockerfile do web (ver scripts/atualizar.sh). */
  readonly VITE_VERSAO?: string
}
