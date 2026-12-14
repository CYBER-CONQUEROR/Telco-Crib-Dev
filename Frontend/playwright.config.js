import { defineConfig } from "@playwright/test";

const devURL = "http://127.0.0.1:5174";
const previewURL = "http://127.0.0.1:4174";

export default defineConfig({
  testDir: "./tests",
  use: { channel: process.env.PLAYWRIGHT_CHANNEL || undefined },
  projects: [
    {
      name: "development",
      testMatch: "auth.spec.js",
      use: { baseURL: devURL },
    },
    {
      name: "production-build",
      testMatch: "api.spec.js",
      use: { baseURL: previewURL },
    },
  ],
  webServer: [
    {
      command: "npm run dev -- --host 127.0.0.1 --port 5174 --strictPort",
      url: devURL,
      env: { VITE_USE_MOCK_AUTH: "true" },
    },
    {
      command:
        "npm run build -- --mode development --outDir .cache/test-build && npm run preview -- --outDir .cache/test-build --host 127.0.0.1 --port 4174 --strictPort",
      url: previewURL,
      env: { VITE_USE_MOCK_AUTH: "true", VITE_API_BASE_URL: "/test-api" },
    },
  ],
});
