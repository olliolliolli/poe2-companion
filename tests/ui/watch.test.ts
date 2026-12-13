// stageWatch: тости поверх гри раз на 15 с. Рекомендація фільтра — один раз на строгість, «Не зараз» — назавжди.
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Client } from "../../src/types";
import { backendFn, toaster } from "./mocks/decky-api";
import { flush } from "./render";

let watch: typeof import("../../src/watch");

const HINT = { target: "3-STRICT", current: "1-REGULAR", style: "DEFAULT", why: "Ти на мапах" };
const base: Client = { found: true, running: true, char: "Ann", level: 10 };

async function tick(state: Partial<Client>) {
  backendFn("client_state").mockResolvedValue({ ok: true, ...base, ...state });
  watch.stageWatch();
  await flush();
}
const titles = () => toaster.toast.mock.calls.map(([x]: any[]) => x.title as string);

beforeEach(async () => {
  vi.resetModules();                     // скинути стан між тіками (персонаж, етап, зони)
  watch = await import("../../src/watch");
});

describe("рекомендація фільтра", () => {
  it("тост показується один раз на строгість, а для нової — знову", async () => {
    await tick({ filter_hint: HINT });
    await tick({ filter_hint: HINT });
    await tick({ filter_hint: HINT });
    expect(titles()).toEqual(["Лут-фільтр: час підняти строгість"]);
    expect(toaster.toast.mock.calls[0][0].body).toBe("Ти на мапах: 1 · Звичайний → 3 · Строгий. PoE2 Companion → Фільтр — одна кнопка.");

    await tick({ filter_hint: { ...HINT, current: "3-STRICT", target: "4-VERY-STRICT" } });
    expect(titles()).toHaveLength(2);
  });

  it("пам'ятає показаний тост після перезапуску плагіна (localStorage)", async () => {
    await tick({ filter_hint: HINT });
    vi.resetModules();
    watch = await import("../../src/watch");
    await tick({ filter_hint: HINT });
    expect(titles()).toHaveLength(1);
  });

  it("«Не зараз» — тосту для цієї строгості не буде", async () => {
    watch.skipHint("3-STRICT");
    await tick({ filter_hint: HINT });
    expect(toaster.toast).not.toHaveBeenCalled();
    expect(watch.hintSkipped()).toEqual(["3-STRICT"]);
  });

  it("skipHint без дублікатів і не більше 10 записів", () => {
    for (let i = 0; i < 12; i++) watch.skipHint(`S${i}`);
    watch.skipHint("S11");
    const s = watch.hintSkipped();
    expect(s).toHaveLength(10);
    expect(s.at(-1)).toBe("S11");
    expect(new Set(s).size).toBe(10);
  });

  it("зіпсований запис у localStorage не ламає підказку", () => {
    localStorage.setItem("p2c_fhint_skip", "{oops");
    expect(watch.hintSkipped()).toEqual([]);
    localStorage.setItem("p2c_fhint_skip", '"str"');
    expect(watch.hintSkipped()).toEqual([]);
  });
});

describe("інші сповіщення", () => {
  it("гра не запущена — тиша", async () => {
    await tick({ running: false, filter_hint: HINT });
    expect(toaster.toast).not.toHaveBeenCalled();
  });

  it("новий етап білда — тост лише при зміні, не на першому тіку", async () => {
    await tick({ stage: { name: "Act 1", file: "a" } });
    await tick({ stage: { name: "Act 1", file: "a" } });
    expect(toaster.toast).not.toHaveBeenCalled();
    await tick({ level: 12, stage: { name: "Act 2", file: "b" } });
    expect(titles()).toEqual(["Рівень 12: новий етап білда"]);
  });

  it("інший персонаж — без хибного тосту етапу", async () => {
    await tick({ stage: { name: "Act 1", file: "a" } });
    await tick({ char: "Bob", stage: { name: "Act 3", file: "c" } });
    expect(toaster.toast).not.toHaveBeenCalled();
  });

  it("нова зона: тост лише без оверлею і лише раз", async () => {
    const guide = { act: 1, tips: ["a", "b", "c"], rewards: ["+10% Fire"] };
    await tick({ zone: "Clearfell", guide, overlay_on: true });
    await tick({ zone: "Clearfell", guide, overlay_on: false });
    expect(toaster.toast).not.toHaveBeenCalled();
    await tick({ zone: "Grelwood", guide, overlay_on: false });
    await tick({ zone: "Grelwood", guide, overlay_on: false });
    expect(titles()).toEqual(["Акт 1 · Grelwood"]);
    expect(toaster.toast.mock.calls[0][0].body).toBe("a · b · Нагорода: +10% Fire");
  });

  it("новий гем на новому рівні", async () => {
    const tr = (now: string[]) => ({ build: "B", level: 0, now: now.map((name) => ({ name, supports: [], from: 1, to: 99 })), soon: [], gear: [], notes: [] });
    await tick({ level: 10, tracker: tr(["Spark"]) });
    await tick({ level: 11, tracker: tr(["Spark", "Arc"]) });
    expect(titles()).toEqual(["Рівень 11: візьми Arc"]);
  });
});
