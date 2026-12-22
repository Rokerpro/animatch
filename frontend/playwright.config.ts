import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  reporter: "list",
  use: { baseURL: "http://localhost:5173", trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "cd ../backend && .venv/bin/uvicorn app.main:app --port 8000",
      url: "http://localhost:8000/docs",
      reuseExistingServer: true,
    },
    {
      command: "npx vite",
      url: "http://localhost:5173",
      reuseExistingServer: true,
    },
  ],
});
