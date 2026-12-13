// Прив'язки L4/R4 на імітації controllerConfiguratorStore. Імітація повторює те, що бачили на пристрої і в
// deckbind: повторний Ensure тієї ж гри — кеш у пам'яті; Reload — збережене; порожня натискна дія при
// збереженні зникає; SetControllerInputBinding без new_binding прибирає прив'язку.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backendFn } from "./mocks/decky-api";

let B: typeof import("../../src/bindings");

const POE2 = 2694490;
const GP_X = { type: 3, gamepad_button: { button: 6 } };
const GP_A = { type: 3, gamepad_button: { button: 3 } };
const KEY = (k: number) => ({ type: 1, keyboard_key: { key: k } });
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));

function layout(l4: any[] | null, r4: any[] | null, extraSets = 0) {
  const act = (b: any[]) => [{ activation: 1, bindings: b, settings: [] }];
  const set = (key: string) => ({
    key,
    source_bindings: [{ key: 5, active_group: { mode: 16, modeid: 7, mode_shift: false,
      inputs: [{ key: 55, activators: l4 ? act(l4) : [] }, { key: 56, activators: r4 ? act(r4) : [] }] } }],
  });
  return { url: "template://gamepad", sets: [set("Default"), ...Array.from({ length: extraSets }, (_, i) => set(`S${i}`))] };
}

class FakeStore {
  saved: Record<number, any> = {};
  EditingConfiguration: any = null;
  EditingConfigurationAppId = 0;
  m_appId = 0;
  m_unControllerIndex = 0;
  m_controllerList = [{ nControllerIndex: 15, eControllerType: 102 }];
  m_updatingEditingConfigurationPromise: Promise<void> | undefined;
  IsUpdatingEditingConfiguration = false;
  BIsPreviewing = false;
  m_locationPathname = "";
  failSave = false;           // Steam «зберігає», але файл не змінюється
  loadDelay = 0;              // скільки Ensure після запуску Steam ще нема розкладки
  ensureCalls: [number, number][] = [];
  edits: any[] = [];

  constructor(cfg: any, other: Record<number, any> = {}) {
    this.saved = { [POE2]: clone(cfg), ...other };
  }
  EnsureEditingConfiguration(app: number, idx: number) {
    this.ensureCalls.push([app, idx]);
    if (this.loadDelay > 0) {
      this.loadDelay--;
      this.EditingConfiguration = null;
      return;
    }
    if (app === this.EditingConfigurationAppId && this.EditingConfiguration) return;   // кеш (перевірено на пристрої)
    this.EditingConfigurationAppId = this.m_appId = app;
    this.m_unControllerIndex = idx;
    this.EditingConfiguration = clone(this.saved[app] ?? { sets: [] });
  }
  ReloadEditingConfiguration() {
    this.EditingConfiguration = clone(this.saved[this.EditingConfigurationAppId]);
  }
  private input(m: any) {
    const set = this.EditingConfiguration.sets.find((s: any) => s.key === m.action_set_key);
    return set.source_bindings.find((b: any) => b.key === m.source_binding_key).active_group.inputs.find((i: any) => i.key === m.input_key);
  }
  SetControllerInputActivator(_app: number, m: any) {
    this.edits.push(["act", m]);
    if (m.activator_index === -1) this.input(m).activators.push({ activation: 1, bindings: [], settings: [] });
  }
  SetControllerInputBinding(_app: number, m: any) {
    this.edits.push(["bind", m]);
    const a = this.input(m).activators[m.activator_index];
    if (!a) return;                                        // дії нема — Steam нічого не робить
    if (m.new_binding) a.bindings[m.binding_index] = clone(m.new_binding);
    else a.bindings.splice(m.binding_index, 1);
  }
  SaveEditingConfiguration(app: number) {
    if (this.failSave) return;
    const c = clone(this.EditingConfiguration);
    for (const s of c.sets) for (const sb of s.source_bindings) for (const i of sb.active_group.inputs)
      i.activators = i.activators.filter((a: any) => a.bindings.length);     // порожня дія не переживає збереження
    this.saved[app] = c;
  }
  savedInput(key: number) {
    return this.saved[POE2].sets[0].source_bindings[0].active_group.inputs.find((i: any) => i.key === key);
  }
}

let store: FakeStore;
const backups: Record<string, any> = {};

function mockBackend() {
  for (const b of ["l4", "r4"]) {
    backups[b] = null;
    backendFn(`${b}_backup`).mockImplementation(async (data?: unknown) => {
      if (data !== undefined && !backups[b]) backups[b] = clone(data);
      return { ok: true, backup: backups[b] };
    });
    backendFn(`${b}_set_state`).mockImplementation(async (bound: boolean) => {
      if (!bound) backups[b] = null;
      return { ok: true };
    });
  }
}

beforeEach(async () => {
  vi.resetModules();
  B = await import("../../src/bindings");
  Object.assign(B.timing, { save: 0, retry: 0, poll: 0, polls: 3 });
  mockBackend();
});

const use = (s: FakeStore) => ((window as any).controllerConfiguratorStore = store = s);
const bindings = (key: number) => store.savedInput(key).activators.map((a: any) => a.bindings);

describe("L4 → Ctrl+C", () => {
  it("звичайна кнопка (X): Ctrl+C, резерв X, стан, редактор повернуто до попередньої гри", async () => {
    use(new FakeStore(layout([GP_X], [GP_A]), { 730: layout(null, null) }));
    store.EnsureEditingConfiguration(730, 15);
    expect(await B.bindL4()).toBe("done");
    expect(bindings(55)).toEqual([[KEY(103), KEY(6)]]);
    expect(backups.l4.activators[0].bindings).toEqual([GP_X]);
    expect(backendFn("l4_set_state")).toHaveBeenLastCalledWith(true);
    expect(store.ensureCalls.at(-1)).toEqual([730, 15]);
  });

  it("уже наше — нічого не міняє", async () => {
    use(new FakeStore(layout([KEY(103), KEY(6)], [GP_A])));
    expect(await B.bindL4()).toBe("already");
    expect(store.edits).toEqual([]);
    expect(backendFn("l4_set_state")).toHaveBeenLastCalledWith(true);
  });

  it("порожня L4 (шаблон Steam): нова дія + Ctrl + C одним збереженням, без відмови", async () => {
    use(new FakeStore(layout(null, null)));
    expect(await B.bindL4()).toBe("done");
    expect(bindings(55)).toEqual([[KEY(103), KEY(6)]]);
    expect(store.edits[0]).toEqual(["act", expect.objectContaining({ activator_index: -1, input_key: 55 })]);
    expect(backups.l4).toEqual({ activators: [], url: "template://gamepad" });
  });

  it("налаштовано по-особливому — відмова без змін і без резерву", async () => {
    const two = layout([GP_X], [GP_A]);
    two.sets[0].source_bindings[0].active_group.inputs[0].activators.push({ activation: 2, bindings: [GP_A], settings: [] });
    for (const cfg of [layout([GP_X, GP_A], null), layout([GP_X], null, 1), two]) {
      use(new FakeStore(cfg));
      await expect(B.bindL4()).rejects.toThrow("по-особливому");
      expect(store.edits).toEqual([]);
      expect(backendFn("l4_backup")).not.toHaveBeenCalledWith(expect.anything());
    }
  });

  it("Steam не зберіг: перевірка по збереженому (Reload), а не по кешу; відкат і скинутий резерв", async () => {
    use(new FakeStore(layout([GP_X], [GP_A])));
    store.failSave = true;
    await expect(B.bindL4()).rejects.toThrow("повернув як було");
    expect(bindings(55)).toEqual([[GP_X]]);
    expect(store.EditingConfiguration.sets[0].source_bindings[0].active_group.inputs[0].activators[0].bindings).toEqual([GP_X]);
    expect(backups.l4).toBeNull();
    expect(backendFn("l4_set_state")).toHaveBeenLastCalledWith(false);
  });

  it("помилка посередині (після Ctrl) — не лишає половинчасту L4 = Ctrl", async () => {
    use(new FakeStore(layout([GP_X], [GP_A])));
    const orig = store.SetControllerInputBinding.bind(store);
    let n = 0;
    store.SetControllerInputBinding = (app: number, m: any) => {
      if (++n === 2) throw new Error("Steam впав");
      orig(app, m);
    };
    await expect(B.bindL4()).rejects.toThrow("повернув як було");
    expect(bindings(55)).toEqual([[GP_X]]);
  });

  it("розкладка ще вантажиться після запуску Steam — чекає, а не відмовляє", async () => {
    use(new FakeStore(layout([GP_X], [GP_A])));
    store.loadDelay = 2;
    expect(await B.bindL4()).toBe("done");
  });

  it("редактор контролера відкритий — просить закрити", async () => {
    use(new FakeStore(layout([GP_X], [GP_A])));
    store.BIsPreviewing = true;
    await expect(B.bindL4()).rejects.toThrow("Закрий налаштування контролера");
  });

  it("старий Steam без ReloadEditingConfiguration — працює як раніше", async () => {
    const s = new FakeStore(layout([GP_X], [GP_A]));
    (s as any).ReloadEditingConfiguration = undefined;
    use(s);
    expect(await B.bindL4()).toBe("done");
  });

  it("прибрати: повертає X і скидає резерв", async () => {
    use(new FakeStore(layout([GP_X], [GP_A])));
    await B.bindL4();
    expect(await B.unbindL4()).toBe("done");
    expect(bindings(55)).toEqual([[GP_X]]);
    expect(backups.l4).toBeNull();
  });

  it("прибрати після порожньої L4 — знову порожня", async () => {
    use(new FakeStore(layout(null, null)));
    await B.bindL4();
    expect(await B.unbindL4()).toBe("done");
    expect(store.savedInput(55).activators).toEqual([]);
  });

  it("гравець змінив L4 сам — не чіпаємо", async () => {
    use(new FakeStore(layout([GP_A], [GP_A])));
    expect(await B.unbindL4()).toBe("changed");
    expect(store.edits).toEqual([]);
    expect(backendFn("l4_set_state")).toHaveBeenLastCalledWith(false);
  });

  it("прибрати, а Steam не зберіг — помилка, стан не скидаємо", async () => {
    use(new FakeStore(layout([GP_X], [GP_A])));
    await B.bindL4();
    backendFn("l4_set_state").mockClear();
    store.failSave = true;
    await expect(B.unbindL4()).rejects.toThrow("перевір L4");
    expect(backendFn("l4_set_state")).not.toHaveBeenCalled();
  });
});

describe("R4 → Pause", () => {
  it("A → Pause і назад", async () => {
    use(new FakeStore(layout([GP_X], [GP_A])));
    expect(await B.bindR4()).toBe("done");
    expect(bindings(56)).toEqual([[KEY(72)]]);
    expect(bindings(55)).toEqual([[GP_X]]);                 // L4 не зачепили
    expect(await B.unbindR4()).toBe("done");
    expect(bindings(56)).toEqual([[GP_A]]);
  });

  it("порожня R4", async () => {
    use(new FakeStore(layout(null, null)));
    expect(await B.bindR4()).toBe("done");
    expect(bindings(56)).toEqual([[KEY(72)]]);
  });

  it("L4 і R4 одночасно — по черзі, обидві збереглись", async () => {
    use(new FakeStore(layout([GP_X], [GP_A])));
    expect(await Promise.all([B.bindL4(), B.bindR4()])).toEqual(["done", "done"]);
    expect(bindings(55)).toEqual([[KEY(103), KEY(6)]]);
    expect(bindings(56)).toEqual([[KEY(72)]]);
  });
});

describe("чисті перевірки", () => {
  it("shapeOf / holds / sameBinding", () => {
    const inp = (acts: any[]) => ({ activators: acts });
    const cfg1 = { sets: [{}] };
    expect(B.shapeOf(cfg1, inp([]), [72])).toBe("empty");
    expect(B.shapeOf(cfg1, inp([{ activation: 1, bindings: [] }]), [72])).toBe("empty");
    expect(B.shapeOf(cfg1, inp([{ activation: 1, bindings: [GP_A] }]), [72])).toBe("simple");
    expect(B.shapeOf(cfg1, inp([{ activation: 3, bindings: [GP_A] }]), [72])).toBe("special");
    expect(B.shapeOf(cfg1, inp([{ activation: 1, bindings: [KEY(72)] }]), [72])).toBe("ours");
    expect(B.shapeOf({ sets: [{}, {}] }, inp([]), [72])).toBe("special");
    expect(B.sameBinding({ ...GP_A, key_binding_data: { keys_bound_utf8: "A" } }, GP_A)).toBe(true);
    expect(B.sameBinding(GP_A, GP_X)).toBe(false);
    expect(B.holds(inp([]), null)).toBe(true);
    expect(B.holds(inp([{ bindings: [GP_A] }]), GP_A)).toBe(true);
    expect(B.holds(inp([{ bindings: [GP_A, GP_X] }]), GP_A)).toBe(false);
  });
});
