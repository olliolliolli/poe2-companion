// Заглушка @decky/api: кожен callable("name") іде у vi.fn з реєстру — тест задає відповідь бекенда
// через backendFn("name").mockResolvedValue(...). Реєстр на globalThis переживає vi.resetModules().
import { vi } from "vitest";

const g = globalThis as any;
const registry: Record<string, ReturnType<typeof vi.fn>> = (g.__p2cBackend ??= {});

export function backendFn(name: string) {
  return (registry[name] ??= vi.fn(async () => ({ ok: false, error: `немає заглушки для ${name}` })));
}
export function resetBackend() {
  for (const k of Object.keys(registry)) delete registry[k];
}
export const callable =
  (name: string) =>
  (...args: unknown[]) =>
    backendFn(name)(...args);
export const toaster = (g.__p2cToaster ??= { toast: vi.fn() });
export const addEventListener = vi.fn();
export const removeEventListener = vi.fn();
export const definePlugin = (fn: unknown) => fn;
