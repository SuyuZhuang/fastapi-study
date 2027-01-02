import { defineConfig } from "@playwright/test"

const baseURL = "http://localhost:5173"

export default defineConfig({
  testDir: "./tests",
  testMatch: "summary-reconnect.spec.ts",
  use: { baseURL, channel: "chrome" },
  webServer: {
    command: "npm run dev -- --port 5173 --strictPort",
    url: baseURL,
    reuseExistingServer: true,
    env: { VITE_API_URL: baseURL },
  },
})
