import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";

export default defineConfig(({ command, mode, isPreview }) => {
  const env = loadEnv(mode, process.cwd());
  const proxy = { "/api/v1": "http://127.0.0.1:8000" };
  return {
    plugins: [react(), tailwind()],
    server: {
      proxy,
      fs: {
        deny: [
          ".env",
          ".env.*",
          "*.{crt,pem,key,p12,pfx,cer,der}",
          ".npmrc",
          ".yarnrc.yml",
          "**/.git/**",
          "**/backend/**",
        ],
      },
    },
    preview: { proxy },
    define: {
      __MOCK_AUTH__:
        command === "serve" &&
        !isPreview &&
        mode === "development" &&
        env.VITE_USE_MOCK_AUTH === "true",
    },
  };
});
