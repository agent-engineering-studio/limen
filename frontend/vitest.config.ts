import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // I test del libro contestuale (#846) leggono gli YAML dei pericoli e i
  // capitoli del libro fuori da frontend/, per verificare formule e ancore.
  server: { fs: { allow: [".."] } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/__tests__/setup.ts"],
    css: false,
  },
});
