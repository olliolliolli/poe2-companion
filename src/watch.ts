import { clientState, toast } from "./backend";
import { t } from "./i18n";
import { STRICT_UA } from "./logic";

// Фонові сповіщення поверх гри (кожні 15 с, навіть коли меню закрите) і пам'ять «Не зараз» для підказки фільтра.

/** Строгості, від яких відмовились кнопкою «Не зараз» у картці рекомендації. */
export function hintSkipped(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem("p2c_fhint_skip") || "[]");
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
}
export function skipHint(target: string) {
  try {
    localStorage.setItem("p2c_fhint_skip", JSON.stringify([...hintSkipped().filter((x) => x !== target), target].slice(-10)));
  } catch {
    /* без пам'яті — лише до перезапуску */
  }
}

// стан між тіками: поточний персонаж, рівень, етап, геми, бачені зони
let lastChar = "";
let lastLevel = 0;
let lastNow = new Set<string>();
const seenZones: Set<string> = (() => {
  try {
    return new Set<string>(JSON.parse(localStorage.getItem("p2c_zones") || "[]"));
  } catch {
    return new Set<string>();
  }
})();
let lastStage = "";

export function stageWatch() {
  clientState()
    .then((r) => {
      if (!r.ok || !r.running) {
        lastStage = "";
        return;
      }
      const fh = r.filter_hint;
      if (fh && !hintSkipped().includes(fh.target)) {
        let shown = "";
        try {
          shown = localStorage.getItem("p2c_fhint") || "";
        } catch {
          /* без пам'яті — покажемо ще раз після перезапуску */
        }
        if (shown !== fh.target) {
          try {
            localStorage.setItem("p2c_fhint", fh.target);
          } catch {
            /* не критично */
          }
          toast(t("Лут-фільтр: час підняти строгість"),
            t("{why}: {cur} → {target}. PoE2 Companion → Фільтр — одна кнопка.", { why: fh.why, cur: t(STRICT_UA[fh.current] || fh.current), target: t(STRICT_UA[fh.target] || fh.target) }));
        }
      }
      const ch = r.char || "";
      if (ch && ch !== lastChar) {
        lastChar = ch;                          // інший персонаж — без хибних тостів
        lastStage = "";
        lastLevel = 0;
        lastNow = new Set();
      }
      const n = r.stage?.name || "";
      if (n && lastStage && n !== lastStage && !r.level_guess)   // рівень-здогадка — не привід для тосту
        toast(t("Рівень {l}: новий етап білда", { l: r.level }), t("Дерево пасивок → Build Planner → «{n}»", { n }));
      if (n && !r.level_guess) lastStage = n;
      // нова зона кампанії — коротка підказка поверх гри
      const z = r.zone || "";
      const zkey = `${ch || lastChar}|${z}`;
      if (z && r.guide && !r.town && !seenZones.has(zkey)) {
        seenZones.add(zkey);
        try {
          localStorage.setItem("p2c_zones", JSON.stringify([...seenZones].slice(-400)));
        } catch {
          /* без збереження — лише до перезапуску */
        }
        const g = r.guide;
        if (!r.overlay_on)                      // оверлей і так показує зону з порадами — тост дублював би його
          toast(t("Акт {a} · {z}", { a: g.act, z }), [...g.tips.slice(0, 2), ...(g.rewards.length ? [t("Нагорода: {r}", { r: g.rewards.join(", ") })] : [])].join(" · "));
      }
      // новий гем за білдом саме на цьому рівні
      const lv = r.level ?? 0;
      const nowArr = r.tracker && !r.tracker.approx ? r.tracker.now : [];
      if (lv && lastLevel && lv > lastLevel && lastNow.size && !r.level_guess) {
        const fresh = nowArr.filter((g) => !lastNow.has(g.name));
        if (fresh.length && !r.overlay_on)      // геми під рівень — теж на панелі оверлею
          toast(t("Рівень {l}: візьми {g}", { l: lv, g: fresh.map((g) => g.name).join(", ") }),
            fresh.map((g) => (g.supports.length ? `${g.name} + ${g.supports.join(", ")}` : g.name)).join(" · "));
      }
      if (lv) lastLevel = lv;
      if (nowArr.length) lastNow = new Set(nowArr.map((g) => g.name));
    })
    .catch(() => undefined);
}
