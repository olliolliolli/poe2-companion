// Тести інтерфейсу (vitest + jsdom). @decky/ui і @decky/api у Steam дає Decky Loader, тож у тестах їх
// підміняють прості заглушки з tests/ui/mocks. Чисту логіку тестуємо напряму — як у decky-lsfg-vk.
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const here = (p: string) => fileURLToPath(new URL(p, import.meta.url));

export default defineConfig({
  resolve: {
    alias: {
      "@decky/ui": here("./tests/ui/mocks/decky-ui.tsx"),
      "@decky/api": here("./tests/ui/mocks/decky-api.ts"),
    },
  },
  test: {
    environment: "jsdom",
    include: ["tests/ui/**/*.test.{ts,tsx}"],
    setupFiles: ["tests/ui/setup.ts"],
  },
});
