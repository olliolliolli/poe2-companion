// Локалізація за мовою інтерфейсу Steam: українська — як є в коді, будь-яка інша мова — англійська.
// Ключ — український текст; змінні в тексті позначаються {name} і підставляються з vars.
import EN from "./i18n_en";

const loc = String((window as any).LocalizationManager?.m_rgLocalesToUse?.[0] || navigator.language || "en").toLowerCase();
export const LANG: "uk" | "en" = loc.startsWith("uk") ? "uk" : "en";

export function t(s: string, vars?: Record<string, string | number | undefined | null>): string {
  let out = LANG === "uk" ? s : EN[s] ?? s;
  // один прохід: {x} усередині підставленого значення (назва білда тощо) не замінюється вдруге
  if (vars) out = out.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k] ?? "") : m));
  return out;
}
