import { defineConfig, devices } from "@playwright/test";

/**
 * Testes de ponta a ponta contra o sistema completo (docker compose up),
 * com a loja de exemplo (APP_ENV=dev). Uso:
 *   E2E_URL=http://localhost:8080 npm run e2e
 */
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  retries: 0,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: process.env.E2E_URL ?? "http://localhost:8080",
    trace: "off",
    ignoreHTTPSErrors: !!process.env.E2E_IGNORAR_CERT,
    launchOptions: process.env.PW_CHROMIUM
      ? { executablePath: process.env.PW_CHROMIUM }
      : {},
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
