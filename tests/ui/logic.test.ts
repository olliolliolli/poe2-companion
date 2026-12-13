// Чисті функції інтерфейсу (колись жили в index.tsx).
import { describe, expect, it, vi } from "vitest";
import {
  MAP_VERDICT, STRICT_UA, VERDICT, bundleText, groupBuilds, lv, noExt, nsName, plural, stageOrder, stages, updText, verdictOf, xpHint,
} from "../../src/logic";
import EN from "../../src/i18n_en";
import type { BuildSum, ItemRes } from "../../src/types";

const item = (verdict: ItemRes["verdict"], kind?: string): ItemRes => ({ verdict, title: "X", lines: [], kind });

describe("verdictOf", () => {
  it("вейстоун бере вердикт мапи, решта — вердикт предмета", () => {
    expect(verdictOf(item("good", "waystone"))).toBe("✅ Безпечна мапа");
    expect(verdictOf(item("no", "waystone"))).toBe("⛔ Небезпечна мапа");
    expect(verdictOf(item("good"))).toBe("✅ Варто взяти");
    expect(verdictOf(item("gem"))).toBe("💎 Гем з білда");
  });
  it("для мапи нема gem/unknown — показує сирий вердикт, а не порожній рядок", () => {
    expect(verdictOf(item("unknown", "waystone"))).toBe("unknown");
    expect(verdictOf({ ...item("good"), verdict: "weird" as any })).toBe("weird");
  });
  it("кожен вердикт має англійський переклад", () => {
    for (const v of [...Object.values(VERDICT), ...Object.values(MAP_VERDICT)]) expect(EN[v], v).toBeTruthy();
  });
  it("англійська мова Steam — англійський вердикт", async () => {
    vi.resetModules();
    const prev = (window as any).LocalizationManager;
    (window as any).LocalizationManager = { m_rgLocalesToUse: ["english"] };
    try {
      const m = await import("../../src/logic");
      expect(m.verdictOf(item("good", "waystone"))).toBe(EN["✅ Безпечна мапа"]);
      expect(m.plural(2, "stage", "stages", "stages")).toBe("2 stages");
    } finally {
      (window as any).LocalizationManager = prev;
      vi.resetModules();
    }
  });
});

describe("plural / stages", () => {
  it("українські форми 1 / 2–4 / 5+ і винятки 11–14", () => {
    expect([1, 2, 4, 5, 11, 12, 14, 21, 22, 25, 101, 111].map(stages)).toEqual([
      "1 етап", "2 етапи", "4 етапи", "5 етапів", "11 етапів", "12 етапів", "14 етапів", "21 етап", "22 етапи", "25 етапів", "101 етап", "111 етапів",
    ]);
    expect(plural(0, "a", "b", "c")).toBe("0 c");
  });
});

describe("тексти встановлення", () => {
  it("нові білди й фільтр", () => {
    expect(bundleText({ builds: [{ file: "a", name: "A" }, { file: "b", name: "B" }], filter: null, command: "" })).toBe("2 етапи білда → Build Planner");
    expect(bundleText({ builds: [], filter: "X.filter", command: "/itemfilter X" })).toBe("фільтр X.filter — у грі: /itemfilter X");
    expect(bundleText({ builds: [{ file: "a", name: "A" }], filter: "F", command: "c" })).toBe("1 етап білда → Build Planner; фільтр F — у грі: c");
  });
  it("оновлення відомого білда: змінені, без змін, старі етапи", () => {
    expect(updText([{ link: "l", name: "N", new: false, changed: 2, added: 1 }])).toBe("«N» оновлено (3 етапи змінено). ");
    expect(updText([{ link: "l", name: "N", new: false, changed: 0, added: 0, stale: ["x"] }])).toBe(
      "«N» — без змін, у тебе найновіша версія. Старі етапи лишились у грі: 1 — видали їх у «Білди в грі». ",
    );
    const b = { builds: [{ file: "a", name: "A", link: "l" }], filter: null, command: "", update: [{ link: "l", name: "N", new: false, changed: 1, added: 0 }] };
    expect(bundleText(b)).toBe("«N» оновлено (1 етап змінено). ");
  });
});

describe("дрібні форматери", () => {
  it("lv — діапазон рівнів", () => {
    expect(lv([1, 100])).toBe("весь час");
    expect(lv([40, 100])).toBe("з 40 рівня");
    expect(lv([10, 20])).toBe("рівні 10–20");
  });
  it("nsName / noExt — назви фільтрів NeverSink", () => {
    expect(nsName("3-STRICT", "DEFAULT")).toBe("NeverSink's filter 2 - 3-STRICT");
    expect(nsName("3-STRICT", "DARKMODE")).toBe("NeverSink's filter 2 - 3-STRICT (darkmode)");
    expect(noExt("A.FILTER")).toBe("A");
  });
  it("STRICT_UA перекладено для кожної строгості", () => {
    for (const v of Object.values(STRICT_UA)) expect(EN[v], v).toBeTruthy();
  });
  it("xpHint — штраф досвіду", () => {
    expect(xpHint(20, 20)).toEqual({ ok: true, text: "Досвід повний (зона 20, ти 20)" });
    expect(xpHint(30, 20)?.ok).toBe(false);
    expect(xpHint(10, 20)?.text).toContain("на 10 рівнів вища");
    expect(xpHint(10, 20, true)).toBeNull();
    expect(xpHint(null, 20)).toBeNull();
  });
});

describe("groupBuilds / stageOrder", () => {
  const b = (file: string, name: string, link?: string): BuildSum => ({ file, name, link });
  it("етапи одного посилання — разом і по порядку; заголовок — повна назва", () => {
    const g = groupBuilds([
      b("3", "Endgame - Ice Monk", "L"),
      b("1", "Act 1 - Ice Monk...", "L"),
      b("2", "Lvl 30-50 - Ice Monk Leveling", "L"),
      b("4", "Solo", undefined),
    ]);
    expect(g).toHaveLength(2);
    expect(g[0].items.map((x) => x.file)).toEqual(["1", "2", "3"]);
    expect(g[0].title).toBe("Ice Monk Leveling");
    expect(g[1]).toEqual({ title: "Solo", items: [b("4", "Solo")] });
  });
  it("порядок етапів", () => {
    expect(["Endgame - x", "Act 2 - x", "Lvl 12-30 - x", "Early Endgame - x", "Other"].map(stageOrder)).toEqual([950, 2, 12, 900, 500]);
  });
});
