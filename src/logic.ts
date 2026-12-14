import { LANG, t } from "./i18n";
import type { BuildSum, Bundle, ItemRes, Upd } from "./types";

// Чисті функції інтерфейсу: без @decky/*, тому їх легко тестувати.

export function plural(n: number, one: string, few: string, many: string) {
  const m10 = n % 10, m100 = n % 100;
  if (LANG !== "uk") return `${n} ${n === 1 ? one : many}`;
  const w = m10 === 1 && m100 !== 11 ? one : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? few : many;
  return `${n} ${w}`;
}

export function stages(n: number) {
  return plural(n, t("етап"), t("етапи"), t("етапів"));
}

export function updText(u: Upd[] | undefined) {
  return (u ?? [])
    .map((x) =>
      (x.new ? "" : x.changed || x.added ? t("«{name}» оновлено ({n} змінено). ", { name: x.name, n: stages(x.changed + x.added) }) : t("«{name}» — без змін, у тебе найновіша версія. ", { name: x.name })) +
      (x.stale?.length ? t("Старі етапи лишились у грі: {n} — видали їх у «Білди в грі». ", { n: x.stale.length }) : ""))
    .join("");
}

export function bundleText(b: Bundle) {
  const n = b.builds.length;
  const u = updText(b.update);
  const filt = b.filter ? t("фільтр {f} — у грі: {cmd}", { f: b.filter, cmd: b.command }) : "";
  if (u) {
    const fresh = (b.update ?? []).some((x) => x.new) || b.builds.some((x) => !x.link);
    return u + (fresh ? t("{n} у Build Planner. ", { n: stages(n) }) : "") + filt;
  }
  return (n ? t("{n} білда → Build Planner", { n: stages(n) }) : "") + (b.filter ? (n ? "; " : "") + filt : "");
}

export const lv = (x: [number, number]) => (x[0] <= 1 && x[1] >= 100 ? t("весь час") : x[1] >= 100 ? t("з {a} рівня", { a: x[0] }) : t("рівні {a}–{b}", { a: x[0], b: x[1] }));

export const STRICT_UA: Record<string, string> = {
  "0-SOFT": "0 · М'який",
  "1-REGULAR": "1 · Звичайний",
  "2-SEMI-STRICT": "2 · Напівстрогий",
  "3-STRICT": "3 · Строгий",
  "4-VERY-STRICT": "4 · Дуже строгий",
  "5-UBER-STRICT": "5 · Убер",
  "6-UBER-PLUS-STRICT": "6 · Убер+",
};

export const nsName = (sx: string, sy: string) =>
  sy === "DEFAULT" ? `NeverSink's filter 2 - ${sx}` : `NeverSink's filter 2 - ${sx} (${sy.toLowerCase()})`;

export const noExt = (x: string) => x.replace(/\.filter$/i, "");

/** Етапи одного білда (одне посилання на сайт або спільна назва) — разом. */

export function groupBuilds(list: BuildSum[]) {
  const by = new Map<string, BuildSum[]>();
  for (const b of list) {
    const key = b.link || b.name.replace(/^(Act\s*\d+|Lvl\s*\d+-\d+|Early Endgame|Endgame|Leveling|Campaign)\s-\s/i, "");
    by.set(key, [...(by.get(key) ?? []), b]);
  }
  return [...by.values()].map((items) => {
    const names = items.map((x) => x.name);
    const rest = (n: string) => n.split(" - ").slice(1).join(" - ");
    // заголовок — найповніша назва етапу (без «...», яким обрізано довгі назви)
    const title =
      items.length > 1
        ? names.map(rest).filter(Boolean).sort((a, b) => Number(a.endsWith("...")) - Number(b.endsWith("...")) || b.length - a.length)[0] || names[0]
        : names[0];
    const t2 = items.find((x) => x.gtitle)?.gtitle || title;      // назва гайду від бекенду (етапи Maxroll теж)
    return { title: t2, items: items.sort((a, b) => (a.lo ?? stageOrder(a.name)) - (b.lo ?? stageOrder(b.name))) };
  });
}

export function stageOrder(n: string) {
  const m = /Lvl\s*(\d+)/i.exec(n);
  if (m) return Number(m[1]);
  if (/^Act\s*(\d+)/i.test(n)) return Number(/\d+/.exec(n)![0]);
  if (/^Early Endgame/i.test(n)) return 900;
  if (/^Endgame/i.test(n)) return 950;
  return 500;
}

/** Штраф досвіду PoE: безпечна різниця рівнів = 3 + рівень/16 (для PoE2 — орієнтовно). */

export function xpHint(char?: number | null, area?: number | null, town?: boolean) {
  if (!char || !area || town) return null;
  const safe = 3 + Math.floor(char / 16);
  const d = char - area;
  if (Math.abs(d) <= safe) return { ok: true, text: t("Досвід повний (зона {a}, ти {c})", { a: area, c: char }) };
  return d > 0
    ? { ok: false, text: t("Ти переріс зону на {d} — досвід урізано. Йди далі по сюжету", { d }) }
    : { ok: false, text: t("Зона на {d} рівнів вища — досвід урізано й небезпечно", { d: -d }) };
}

export const VERDICT: Record<string, string> = { good: "✅ Варто взяти", ok: "🟡 Можливо", no: "❌ Не для білда", gem: "💎 Гем з білда", unknown: "❔ Не впізнав" };
export const MAP_VERDICT: Record<string, string> = { good: "✅ Безпечна мапа", ok: "🟡 Обережно", no: "⛔ Небезпечна мапа" };

export const verdictOf = (r: ItemRes) => {
  const v = r.kind === "waystone" ? MAP_VERDICT[r.verdict] : VERDICT[r.verdict];
  return v ? t(v) : r.verdict;
};
