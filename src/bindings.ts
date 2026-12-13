// Прив'язки L4 → Ctrl+C (ціна предмета) і R4 → Pause (оверлей) через редактор розкладок Steam —
// той самий controllerConfiguratorStore, що й «Налаштування контролера».
//
// Звірено з Lapin/deckbind (MIT, server/steam.js, spike/NOTES.md); ідеї, код написано заново:
//  - нова натискна дія на порожній кнопці: SetControllerInputActivator з activator_index -1, прив'язки — ДО
//    збереження (порожню дію SaveEditingConfiguration викидає); у них це AddPress;
//  - прибрати прив'язку — SetControllerInputBinding без new_binding;
//  - після Save — пауза ~400 мс і перечитування розкладки.
// Від себе (перевірено на пристрої 13.12): повторний EnsureEditingConfiguration тієї ж гри повертає кешований
// об'єкт із правками в пам'яті, тож «Steam зберіг» перевіряємо після ReloadEditingConfiguration — по збереженому.
// SetActiveInputBinding, який кличе deckbind, у Steam на пристрої немає.
import { l4Backup, l4GetBackup, l4SetState, r4Backup, r4GetBackup, r4SetState } from "./backend";
import { t } from "./i18n";
import type { Res } from "./types";

export const POE2 = 2694490, SRC_SW = 5, IN_L4 = 55, IN_R4 = 56, T_KEY = 1, K_LCTRL = 103, K_C = 6;
export const K_PAUSE = 72; // Steam keyboard_key = HID usage: 72 = Pause/Break (у X — keysym Pause); PoE2 її не використовує
const MODE_SWITCHES = 16;

/** Паузи (мс); тести ставлять 0. */
export const timing = { save: 400, retry: 900, poll: 150, polls: 20 };

type Spec = {
  input: number;
  keys: number[];
  name: string;
  backup: (data: unknown) => Promise<Res<{ backup: any }>>;
  getBackup: () => Promise<Res<{ backup: any }>>;
  setState: (bound: boolean) => Promise<Res<{}>>;
  missing: () => string;
  special: () => string;
  backupFail: () => string;
};

const L4: Spec = {
  input: IN_L4, keys: [K_LCTRL, K_C], name: "L4", backup: l4Backup, getBackup: l4GetBackup, setState: l4SetState,
  missing: () => t("L4 не знайдено в розкладці PoE2"),
  special: () => t("L4 у твоїй розкладці PoE2 налаштовано по-особливому — не чіпаю. Прив'яжи вручну: L4 → Left Control + C"),
  backupFail: () => t("Не вдалося зберегти резервну копію L4 — нічого не змінював"),
};
const R4: Spec = {
  input: IN_R4, keys: [K_PAUSE], name: "R4", backup: r4Backup, getBackup: r4GetBackup, setState: r4SetState,
  missing: () => t("R4 не знайдено в розкладці PoE2"),
  special: () => t("R4 у твоїй розкладці PoE2 налаштовано по-особливому — не чіпаю. Прив'яжи вручну: R4 → Pause"),
  backupFail: () => t("Не вдалося зберегти резервну копію R4 — нічого не змінював"),
};

const CCS = () => (window as any).controllerConfiguratorStore;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const keyBinding = (k: number) => ({ type: T_KEY, keyboard_key: { key: k } });

export const keysOf = (inp: any) =>
  (inp?.activators?.[0]?.bindings ?? []).map((b: any) => b?.keyboard_key?.key ?? (b?.type === T_KEY ? -1 : `t${b?.type}`));
const isOursFor = (keys: number[]) => (inp: any) => inp?.activators?.length === 1 && JSON.stringify(keysOf(inp)) === JSON.stringify(keys);
export const isOurs = isOursFor(L4.keys);
export const isR4Ours = isOursFor(R4.keys);

/** Що зараз на кнопці: "ours" — наше; "empty" — нічого; "simple" — одна звичайна дія з однією прив'язкою
 *  (зазвичай кнопка геймпада); "special" — кілька дій, довге натискання, кілька команд чи наборів дій. */
export function shapeOf(cfg: any, inp: any, keys: number[]): "ours" | "empty" | "simple" | "special" {
  if (isOursFor(keys)(inp)) return "ours";
  if ((cfg?.sets?.length ?? 0) !== 1) return "special";
  const acts = inp?.activators ?? [];
  if (acts.length === 0 || (acts.length === 1 && (acts[0].bindings ?? []).length === 0)) return "empty";
  if (acts.length === 1 && acts[0].activation === 1 && acts[0].bindings.length === 1) return "simple";
  return "special";
}

/** Однакова прив'язка (без службових полів Steam на кшталт key_binding_data). */
export function sameBinding(a: any, b: any) {
  const sig = (x: any) => JSON.stringify([x?.type, x?.keyboard_key?.key, x?.gamepad_button?.button, x?.mouse_button?.button,
    x?.mouse_wheel?.button, x?.controller_action?.action, x?.game_action?.action_name]);
  return sig(a) === sig(b);
}

/** На кнопці рівно orig (або нічого, якщо orig нема). */
export function holds(inp: any, orig: any) {
  const acts = inp?.activators ?? [];
  if (!orig) return acts.every((a: any) => !(a.bindings ?? []).length);
  return acts.length === 1 && (acts[0].bindings ?? []).length === 1 && sameBinding(acts[0].bindings[0], orig);
}

async function settle(s: any) {
  await s.m_updatingEditingConfigurationPromise;
  for (let i = 0; i < timing.polls && s.IsUpdatingEditingConfiguration === true; i++) {
    await sleep(timing.poll);
    await s.m_updatingEditingConfigurationPromise;
  }
}

/** Розкладка PoE2 у редакторі Steam. fresh — перечитати збережене (ReloadEditingConfiguration), а не кеш. */
async function open(spec: Spec, fresh = false) {
  const s = CCS();
  if (!s) throw new Error(t("редактор розкладок Steam недоступний (оновлення Steam?)"));
  if (s.BIsPreviewing || s.m_locationPathname) throw new Error(t("Закрий налаштування контролера Steam і спробуй ще раз"));
  const c = (s.m_controllerList || []).find((x: any) => x.eControllerType === 102) ?? (s.m_controllerList || [])[0];
  if (!c) throw new Error(t("вбудований контролер не знайдено"));
  const old = s.EditingConfiguration;
  const reload = fresh && s.EditingConfigurationAppId === POE2 && typeof s.ReloadEditingConfiguration === "function";
  if (reload) s.ReloadEditingConfiguration();
  else s.EnsureEditingConfiguration(POE2, c.nControllerIndex);
  // одразу після запуску Steam розкладку ще вантажать — чекаємо до ~3 с, а не відмовляємо з першої спроби
  for (let i = 0; ; i++) {
    await settle(s);
    const cfg = s.EditingConfiguration;
    if (s.EditingConfigurationAppId === POE2 && cfg && (!reload || cfg !== old || i >= timing.polls)) break;
    if (i >= timing.polls) throw new Error(t("Steam не відкрив розкладку PoE2"));
    await sleep(timing.poll);
    if (!reload && (!cfg || s.EditingConfigurationAppId !== POE2)) s.EnsureEditingConfiguration(POE2, c.nControllerIndex);
  }
  const cfg = s.EditingConfiguration;
  const set = cfg.sets?.[0];
  const group = set?.source_bindings?.find((b: any) => b.key === SRC_SW)?.active_group;
  const inp = group?.inputs?.find((i: any) => i.key === spec.input);
  if (!set || !group || group.mode !== MODE_SWITCHES || !inp) throw new Error(spec.missing());
  return { idx: c.nControllerIndex, cfg, set, group, inp };
}
type Ctx = Awaited<ReturnType<typeof open>>;

const baseMsg = (ctx: Ctx, input: number) => ({
  action_set_key: ctx.set.key, source_binding_key: SRC_SW, input_key: input,
  modeid: ctx.group.modeid, mode_shift: !!ctx.group.mode_shift, source_mode: ctx.group.mode,
});

/** Одна прив'язка: замінити (nb) або прибрати (без nb), і зберегти. */
async function setBinding(spec: Spec, ctx: Ctx, bindingIndex: number, nb?: any) {
  const s = CCS();
  const m: any = { ...baseMsg(ctx, spec.input), activator_index: 0, binding_index: bindingIndex };
  if (nb) m.new_binding = nb;
  s.SetControllerInputBinding(POE2, m);
  await settle(s);
  s.SaveEditingConfiguration(POE2);
  await settle(s);
}

/** Порожня кнопка: нова натискна дія + усі прив'язки, одне збереження (як AddPress у deckbind). */
async function addPress(spec: Spec, ctx: Ctx, bindings: any[]) {
  const s = CCS();
  const base = baseMsg(ctx, spec.input);
  const inpNow = () =>
    s.EditingConfiguration?.sets?.[0]?.source_bindings?.find((b: any) => b.key === SRC_SW)?.active_group?.inputs
      ?.find((i: any) => i.key === spec.input);
  let idx = 0;
  if (!(inpNow()?.activators ?? []).length) {
    s.SetControllerInputActivator(POE2, { ...base, activator_index: -1 });
    await settle(s);
    idx = (inpNow()?.activators?.length ?? 0) - 1;
    if (idx < 0) throw new Error("activator");
  }
  for (let i = 0; i < bindings.length; i++) {
    s.SetControllerInputBinding(POE2, { ...base, activator_index: idx, binding_index: i, new_binding: bindings[i] });
    await settle(s);
  }
  s.SaveEditingConfiguration(POE2);
  await settle(s);
}

/** Чекати, доки збережена розкладка задовольнить check (дві спроби: Steam пише файл не миттєво). */
async function verify(spec: Spec, check: (inp: any) => boolean) {
  for (const wait of [timing.save, timing.retry]) {
    await sleep(wait);
    if (check((await open(spec, true)).inp)) return true;
  }
  return false;
}

/** Повернути на кнопку orig (або очистити) і перевірити, що Steam це зберіг. */
async function restore(spec: Spec, orig: any) {
  let ctx = await open(spec);
  const n = ctx.inp.activators?.[0]?.bindings?.length ?? 0;
  for (let i = n - 1; i >= 1; i--) {
    await setBinding(spec, ctx, i);                 // спершу зайві (C), потім перша
    ctx = await open(spec);
  }
  if (n >= 1) await setBinding(spec, ctx, 0, orig ?? undefined);
  else if (orig) await addPress(spec, ctx, [orig]);
  return verify(spec, (inp) => holds(inp, orig));
}

async function bindInner(spec: Spec): Promise<string> {
  let ctx = await open(spec);
  const shape = shapeOf(ctx.cfg, ctx.inp, spec.keys);
  if (shape === "ours") {
    await spec.setState(true);
    return "already";
  }
  if (shape === "special") throw new Error(spec.special());
  const acts = ctx.inp.activators ?? [];
  const bk = await spec.backup({ activators: acts, url: ctx.cfg.url ?? "" });
  if (!bk.ok || !bk.backup) throw new Error(spec.backupFail());
  const orig = acts[0]?.bindings?.[0] ?? null;      // відкат — до того, що було щойно, а не до давнього резерву бекенда
  try {
    if (shape === "empty") await addPress(spec, ctx, spec.keys.map(keyBinding));
    else
      for (let i = 0; i < spec.keys.length; i++) {
        if (i) ctx = await open(spec);
        await setBinding(spec, ctx, i ? ctx.inp.activators[0].bindings.length : 0, keyBinding(spec.keys[i]));
      }
    if (!(await verify(spec, isOursFor(spec.keys)))) throw new Error("not saved");
  } catch {
    // половинчасту прив'язку (L4 = лише Ctrl — у PoE2 це toggle_skill_bar) не лишаємо
    const back = await restore(spec, orig).catch(() => false);
    if (back) await spec.setState(false).catch(() => undefined);      // скинути резерв: кнопка знову як була
    throw new Error(back
      ? t("Steam не зберіг прив'язку — повернув як було. Спробуй ще раз або прив'яжи вручну")
      : t("Steam не зберіг прив'язку — перевір {b} у налаштуваннях контролера Steam", { b: spec.name }));
  }
  await spec.setState(true);
  return "done";
}

async function unbindInner(spec: Spec): Promise<string> {
  const ctx = await open(spec);
  if (!isOursFor(spec.keys)(ctx.inp)) {
    await spec.setState(false);
    return "changed";                               // гравець змінив кнопку сам — не чіпаємо
  }
  const b = await spec.getBackup();
  const orig = b.ok ? b.backup?.activators?.[0]?.bindings?.[0] ?? null : null;   // без копії — кнопка стане порожньою
  if (!(await restore(spec, orig)))
    throw new Error(t("Steam не зберіг прив'язку — перевір {b} у налаштуваннях контролера Steam", { b: spec.name }));
  await spec.setState(false);
  return "done";
}

/** Повернути редактор Steam до гри, яку він редагував до нас. */
function restoreEditor(prev: { app: number | null; idx: number | null }) {
  const s = CCS();
  try {
    if (s && prev.app != null && prev.app > 0 && prev.app !== POE2) s.EnsureEditingConfiguration(prev.app, prev.idx);
  } catch {
    /* не критично */
  }
}

// Одна зміна за раз: L4 і R4 — той самий редактор Steam
let queue: Promise<unknown> = Promise.resolve();
function exclusive(fn: () => Promise<string>): Promise<string> {
  const run = queue.then(async () => {
    const prev = { app: CCS()?.m_appId ?? null, idx: CCS()?.m_unControllerIndex ?? null };
    try {
      return await fn();
    } finally {
      restoreEditor(prev);
    }
  });
  queue = run.catch(() => undefined);
  return run;
}

export const bindL4 = () => exclusive(() => bindInner(L4));
export const unbindL4 = () => exclusive(() => unbindInner(L4));
export const bindR4 = () => exclusive(() => bindInner(R4));
export const unbindR4 = () => exclusive(() => unbindInner(R4));
