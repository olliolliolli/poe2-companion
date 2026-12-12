import {
  Dropdown,
  Field,
  Focusable,
  ModalRoot,
  Navigation,
  PanelSection,
  PanelSectionRow,
  TextField,
  showModal,
  staticClasses,
  useQuickAccessVisible,
} from "@decky/ui";
import { callable, definePlugin, toaster } from "@decky/api";
import { useEffect, useRef, useState } from "react";
import { FaSkull } from "react-icons/fa";
import { FButton } from "./fbutton";
import { useGamepadScroll } from "./scroll";

// ------------------------------------------------------------------ типи й виклики бекенда

type Res<T> = ({ ok: true } & T) | { ok: false; error: string };
type BuildSum = { file: string; name: string; class?: string; author?: string; t?: number; path?: string; link?: string };
type FilterSt = { name?: string; installed: boolean; tag?: string; latest?: string | null; update?: boolean; strictness?: string; style?: string;
  game?: { selected: string; loaded: string }; custom?: { name: string; t: number };
  running?: boolean; active?: boolean; custom_active?: boolean; reload_needed?: boolean };
type Tracked = { link: string; host?: string; name: string; author: string; files: number; days: number; due: boolean; updated: number };
type Status = { install: string; compat: string; docs: string; client: string; filter: FilterSt; builds: BuildSum[]; tracked?: Tracked[] };
type Plan = {
  name: string; author: string; link: string; class: string; description: string;
  skills: { name: string; lv: [number, number]; supports: string[]; note: string }[];
  passive_stages: { lv: [number, number]; count: number }[];
  passive_notes: { lv: [number, number]; note: string }[];
  gear: { slot: string; lv: [number, number]; unique: string; note: string }[];
  passives_total: number;
};
type Client = {
  found: boolean; running?: boolean; zone?: string | null; area_level?: number | null; char?: string | null; cls?: string | null;
  level?: number | null; deaths?: number; whispers?: { t: string | null; who: string; msg: string }[];
};
type Prices = { league: string; primary: string; rates: Record<string, number>; t?: number; lines: { id: string; name: string; value: number; change: number | null }[] };

const getStatus = callable<[], Res<Status>>("status");
const filterOptions = callable<[], Res<{ strictness: string[]; styles: string[]; name: string }>>("filter_options");
const activateFilter = callable<[string], Res<{ selected: string }>>("activate_filter");
const installFilter = callable<[string, string], Res<{ tag: string; first: boolean; name: string; switch: string }>>("install_filter");
const importBuild = callable<[string], Res<{ build: BuildSum }>>("import_build");
type DlItem = { path: string; t: number; kind: "zip" | "build" | "filter"; name: string; builds?: string[]; class?: string };
type Upd = { link: string; name: string; new: boolean; changed: number; added: number; stale?: string[] };
type Bundle = { builds: BuildSum[]; filter: string | null; command: string; errors?: string[]; update?: Upd[] };
const getDownloads = callable<[number], Res<{ files: DlItem[] }>>("downloads");
const importBundle = callable<[string[]], Res<Bundle>>("import_bundle");
const markChecked = callable<[string], Res<{}>>("mark_checked");

// ---------- стеження за Downloads після відкриття сайту білдів (працює й коли меню закрите)
let watchSince = 0;
let watchUntil = 0;
let watchTimer = 0;
let lastNew = 0;
let pending: string[] = [];
let ticking = false;
const failed = new Set<string>();
const bundleListeners = new Set<(b: Bundle) => void>();

function stages(n: number) {
  const m10 = n % 10, m100 = n % 100;
  const w = m10 === 1 && m100 !== 11 ? "етап" : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? "етапи" : "етапів";
  return `${n} ${w}`;
}

function updText(u: Upd[] | undefined) {
  return (u ?? [])
    .map((x) =>
      (x.new ? "" : x.changed || x.added ? `«${x.name}» оновлено (${stages(x.changed + x.added)} змінено). ` : `«${x.name}» — без змін, у тебе найновіша версія. `) +
      (x.stale?.length ? `Старі етапи лишились у грі: ${x.stale.length} — видали їх у «Білди в грі». ` : ""))
    .join("");
}

function bundleText(b: Bundle) {
  const n = b.builds.length;
  const u = updText(b.update);
  const filt = b.filter ? `фільтр ${b.filter} — у грі: ${b.command}` : "";
  if (u) {
    const fresh = (b.update ?? []).some((x) => x.new) || b.builds.some((x) => !x.link);
    return u + (fresh ? `${stages(n)} у Build Planner. ` : "") + filt;
  }
  return (n ? `${stages(n)} білда → Build Planner` : "") + (b.filter ? `${n ? "; " : ""}фільтр ${b.filter} — у грі: ${b.command}` : "");
}

async function watchTick() {
  if (ticking) return;
  ticking = true;
  try {
    if (Date.now() > watchUntil && !pending.length) {
      window.clearInterval(watchTimer);
      watchTimer = 0;
      return;
    }
    const r = await getDownloads(watchSince).catch(() => null);
    if (!r || !r.ok) return;
    const fresh = r.files.map((f) => f.path).filter((x) => !pending.includes(x) && !failed.has(x));
    if (fresh.length) {
      pending = pending.concat(fresh);
      lastNew = Date.now();
      return;                               // чекаємо, поки докачаються інші файли (ZIP + фільтр)
    }
    if (pending.length && Date.now() - lastNew > 4000) {
      const paths = pending;
      pending = [];
      const b = await importBundle(paths).catch((e) => ({ ok: false as const, error: String(e) }));
      if (!b.ok) {
        paths.forEach((x) => failed.add(x));
        if (/запусти PoE2/.test(b.error)) watchUntil = 0;     // далі чекати марно
        toast("PoE2 Companion: не вдалося встановити", b.error);
        return;
      }
      toast("Встановлено з Downloads", bundleText(b) + (b.errors?.length ? ` (пропущено: ${b.errors.length})` : ""));
      bundleListeners.forEach((f) => f(b));
    }
  } finally {
    ticking = false;
  }
}

/** Відкрити сайт білдів і 10 хв ловити завантажені .build / ZIP / .filter — ставити самі. */
function openBuildSite(url: string) {
  watchSince = Math.floor(Date.now() / 1000) - 5;
  watchUntil = Date.now() + 10 * 60 * 1000;
  pending = [];
  if (!watchTimer) watchTimer = window.setInterval(watchTick, 2000);
  Navigation.NavigateToExternalWeb(url);
}
const readBuild = callable<[string], Res<{ summary: BuildSum; plan: Plan }>>("read_build");
const deleteBuild = callable<[string], Res<{}>>("delete_build");
const clientState = callable<[], Res<Client>>("client_state");
const getPrices = callable<[string], Res<Prices>>("prices");

const toast = (title: string, body = "") => toaster.toast({ title, body });
const err = (r: { ok: false; error: string }) => toast("PoE2 Companion", r.error);

/** Копіювання в CEF Steam. Потрібен документ того вікна, де натиснули (QAM — окреме вікно),
 *  і виклик одразу в обробнику натискання, до будь-якого await. */
function copyText(text: string, doc: Document = document): boolean {
  const prev = doc.activeElement as HTMLElement | null;
  try {
    const el = doc.createElement("textarea");
    el.value = text;
    el.setAttribute("readonly", "");
    el.style.position = "fixed";
    el.style.opacity = "0";
    doc.body.appendChild(el);
    el.focus();
    el.select();
    const ok = doc.execCommand("copy");
    doc.body.removeChild(el);
    return ok;
  } catch {
    return false;
  } finally {
    try {
      prev?.focus?.({ preventScroll: true });
    } catch {
      /* елемента вже немає */
    }
  }
}

const docOf = (e: any): Document => (e?.currentTarget as HTMLElement | undefined)?.ownerDocument ?? (e?.target as HTMLElement | undefined)?.ownerDocument ?? document;

function copy(e: any, text: string, what = "Скопійовано") {
  const ok = copyText(text, docOf(e));
  toast(ok ? what : "Не вдалося скопіювати", ok ? `${text} — у грі Enter, Ctrl+V, Enter` : `Введи в чаті вручну: ${text}`);
}

const openWeb = (url: string) => {
  Navigation.NavigateToExternalWeb(url);
};

// ------------------------------------------------------------------ стилі

// Палітра PoE2: темний камінь, багряно-червоні акценти, золото заголовків, кістяний текст
const GOLD = "#d4ad62";
const RED = "#b3221c";
const RED_HI = "#e0362c";
const BONE = "#e8dcc4";
const WARN = "#e8a33a";
const GOOD = "#8fca7a";
const SERIF = "Fontin, 'Fontin SmallCaps', 'Trajan Pro', Georgia, 'Times New Roman', serif";
const card: React.CSSProperties = {
  background: "linear-gradient(180deg, rgba(46,14,12,0.92), rgba(15,10,9,0.92))",
  border: "1px solid rgba(150,32,26,0.65)",
  boxShadow: "inset 0 0 18px rgba(0,0,0,0.65), 0 0 6px rgba(120,16,12,0.25)",
  borderRadius: "3px",
  padding: "10px 12px",
  margin: "4px 0",
  fontSize: "13px",
  lineHeight: 1.35,
  color: BONE,
};
const muted: React.CSSProperties = { color: "#a39684", fontSize: "12px" };
const dark: React.CSSProperties = {
  background: "linear-gradient(180deg, #2b1411, #160b0a)",
  border: "1px solid #5a1d18",
  borderRadius: "3px",
  color: BONE,
};
const primary: React.CSSProperties = {
  background: `linear-gradient(180deg, ${RED}, #6a0e0b)`,
  border: `1px solid ${RED_HI}`,
  borderRadius: "3px",
  color: "#f6e7c9",
  fontWeight: 700,
  textShadow: "0 1px 2px #000",
  letterSpacing: "0.3px",
};
const btn: React.CSSProperties = { ...dark, width: "100%", minWidth: 0, padding: "8px 10px", marginTop: "6px" };
const lv = (x: [number, number]) => (x[0] <= 1 && x[1] >= 100 ? "весь час" : x[1] >= 100 ? `з ${x[0]} рівня` : `рівні ${x[0]}–${x[1]}`);

function InfoRow({ children, style }: { children: any; style?: React.CSSProperties }) {
  const [f, setF] = useState(false);
  return (
    <Focusable
      noFocusRing
      onActivate={() => undefined}
      onGamepadFocus={() => setF(true)}
      onGamepadBlur={() => setF(false)}
      style={{
        borderRadius: 3,
        ...style,
        ...(f ? { outline: "2px solid #f0c27a", outlineOffset: "-2px", background: "rgba(224,54,44,.22)", boxShadow: "0 0 10px rgba(224,54,44,.6)" } : {}),
      }}
    >
      {children}
    </Focusable>
  );
}

function Card({ children, style }: { children: any; style?: React.CSSProperties }) {
  return <div style={{ ...card, ...style }}>{children}</div>;
}

/** Заголовок розділу: золото з червоним орнаментом під ним. */
function H({ children, top = 10 }: { children: any; top?: number }) {
  return (
    <div style={{ marginTop: top, width: "100%" }}>
      <div style={{ fontFamily: SERIF, color: GOLD, fontSize: 13, fontWeight: 700, letterSpacing: "1.2px", textTransform: "uppercase", textShadow: "0 1px 3px #000" }}>
        {children}
      </div>
      <div style={{ height: 1, marginTop: 3, background: `linear-gradient(90deg, ${RED_HI}, rgba(179,34,28,0.35) 60%, transparent)` }} />
    </div>
  );
}

// ------------------------------------------------------------------ вкладка «Фільтр»

const STRICT_UA: Record<string, string> = {
  "0-SOFT": "0 · М'який (початок ліги)",
  "1-REGULAR": "1 · Звичайний",
  "2-SEMI-STRICT": "2 · Напівстрогий",
  "3-STRICT": "3 · Строгий (мапи)",
  "4-VERY-STRICT": "4 · Дуже строгий",
  "5-UBER-STRICT": "5 · Убер",
  "6-UBER-PLUS-STRICT": "6 · Убер+",
};

const filterChoice: { strict?: string; style?: string } = {};

function FilterTab({ st, reload }: { st: Status; reload: () => void }) {
  const [opts, setOpts] = useState<{ strictness: string[]; styles: string[]; name: string } | null>(null);
  // вибір живе поза компонентом: випадний список відкривається в окремому вікні, Decky ховає й
  // заново монтує вміст меню — локальний стан скидався б на «Звичайний»
  const [strict, setStrictS] = useState(filterChoice.strict || st.filter.strictness || "1-REGULAR");
  const [style, setStyleS] = useState(filterChoice.style || st.filter.style || "DEFAULT");
  const setStrict = (v: string) => {
    filterChoice.strict = v;
    setStrictS(v);
  };
  const setStyle = (v: string) => {
    filterChoice.style = v;
    setStyleS(v);
  };
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    filterOptions().then((r) => r.ok && setOpts(r));
  }, []);
  // назва фільтра в грі — як на сайті NeverSink (для вибраної строгості / стилю)
  const nsName = (sx: string, sy: string) =>
    sy === "DEFAULT" ? `NeverSink's filter 2 - ${sx}` : `NeverSink's filter 2 - ${sx} (${sy.toLowerCase()})`;
  const name = st.filter.name && st.filter.name !== "Decky" ? st.filter.name : nsName(strict, style);
  const f = st.filter;
  const install = async () => {
    setBusy(true);
    const r = await installFilter(strict, style).catch((e) => ({ ok: false as const, error: String(e) }));
    setBusy(false);
    if (!r.ok) { err(r); return; }
    const nm = r.name || name;
    const body = r.switch === "switched"
      ? `У грі тепер «${nm}» — діятиме з наступного запуску`
      : r.switch === "pending"
        ? `Гра зараз використовує попередній фільтр — вибери «${nm}» в Options → Game → Item Filter`
        : !f.active
      ? f.running
        ? `У грі: Options → Game → Item Filter → ${nm}`
        : `Натисни «Зробити активним у грі» — або вибери «${nm}» в Options → Game → Item Filter`
      : f.running
        ? "Гра візьме оновлення після перезапуску або повторного вибору фільтра в Options → Game → Item Filter"
        : "Гра візьме його при наступному запуску";
    toast(`«${nm}» ${r.tag} встановлено`, body);
    reload();
  };
  const activate = async (which: string) => {
    setBusy(true);
    const r = await activateFilter(which).catch((e) => ({ ok: false as const, error: String(e) }));
    setBusy(false);
    if (!r.ok) { err(r); return; }
    toast("Фільтр вибрано в грі", `${which} — діятиме з наступного запуску PoE2`);
    reload();
  };
  return (
    <>
      <PanelSectionRow>
        <Card>
          <div style={{ fontFamily: SERIF, fontWeight: 700, color: GOLD, letterSpacing: "0.8px" }}>Лут-фільтр NeverSink</div>
          {f.installed ? (
            <div>
              Встановлено «{f.name}» · {f.tag} · {STRICT_UA[f.strictness || ""] || f.strictness}
              {f.update && <div style={{ color: WARN, marginTop: 4 }}>Є новіша версія {f.latest} — натисни «Оновити»</div>}
            </div>
          ) : (
            <div style={muted}>Ще не встановлено. Найновіша версія: {f.latest || "—"}</div>
          )}
          {f.reload_needed && (
            <div style={{ color: WARN, marginTop: 6 }}>Оновлено під час гри — гра візьме після перезапуску або повторного вибору в Options → Game → Item Filter</div>
          )}
          {f.game?.selected ? (
            <div style={{ marginTop: 6, color: f.game.loaded === f.game.selected ? GOOD : WARN }}>
              У грі зараз: {f.game.selected.replace(/\.filter$/, "")}
              {f.game.loaded === f.game.selected ? " — завантажено ✓" : " — гра ще не завантажила (перезапусти гру)"}
            </div>
          ) : (
            <div style={{ ...muted, marginTop: 6 }}>У грі фільтр ще не вибрано: Options → Game → Item Filter</div>
          )}
          {f.custom?.name && <div style={{ ...muted, marginTop: 2 }}>Фільтр під білд: {f.custom.name} — /itemfilter {f.custom.name}</div>}
        </Card>
      </PanelSectionRow>
      <PanelSectionRow>
        <Field label="Строгість" childrenContainerWidth="max" bottomSeparator="none">
          <Dropdown
            selectedOption={strict}
            rgOptions={(opts?.strictness || Object.keys(STRICT_UA)).map((s) => ({ data: s, label: STRICT_UA[s] || s }))}
            onChange={(o) => setStrict(o.data)}
          />
        </Field>
      </PanelSectionRow>
      <PanelSectionRow>
        <Field label="Стиль" childrenContainerWidth="max" bottomSeparator="none">
          <Dropdown
            selectedOption={style}
            rgOptions={(opts?.styles || ["DEFAULT"]).map((s) => ({ data: s, label: s === "DEFAULT" ? "Стандартний" : s[0] + s.slice(1).toLowerCase() }))}
            onChange={(o) => setStyle(o.data)}
          />
        </Field>
      </PanelSectionRow>
      <PanelSectionRow>
        <FButton style={{ ...btn, ...primary }} disabled={busy || !st.docs} onClick={install}>
          {busy ? "Завантажую…" : f.installed ? (f.update ? "Оновити фільтр" : "Встановити вибраний") : "Встановити фільтр"}
        </FButton>
      </PanelSectionRow>
      {f.installed && !f.active && !f.running && (
        <PanelSectionRow>
          <FButton style={{ ...btn, ...(f.custom_active ? {} : primary) }} disabled={busy} onClick={() => activate(name)}>
            Зробити {name} активним у грі{f.game?.selected ? ` (зараз: ${f.game.selected.replace(/\.filter$/, "")})` : ""}
          </FButton>
        </PanelSectionRow>
      )}
      {f.custom?.name && !f.custom_active && !f.running && (
        <PanelSectionRow>
          <FButton style={{ ...btn, ...primary }} disabled={busy} onClick={() => activate(f.custom!.name)}>
            Зробити фільтр під білд ({f.custom.name}) активним
          </FButton>
        </PanelSectionRow>
      )}
      {f.installed && (
        <PanelSectionRow>
          <FButton style={btn} onClick={(e: any) => copy(e, `/itemfilter ${name}`, "Команду скопійовано")}>
            Копіювати /itemfilter {name} <span style={muted}>(для чату, потрібна клавіатура)</span>
          </FButton>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <div style={{ ...muted, marginTop: 6 }}>
          Строгість: на початку ліги 0–1, на мапах 2–3, далі 4+. Перевизначає лише файл {name}.filter — твої інші фільтри не чіпаються.
          {!st.docs && " Спершу один раз запусти PoE2."}
        </div>
      </PanelSectionRow>
    </>
  );
}

// ------------------------------------------------------------------ вкладка «Білди»

function BuildView({ file, closeModal, onDeleted }: { file: string; closeModal?: () => void; onDeleted: () => void }) {
  const [plan, setPlan] = useState<Plan | null>(null);
  useEffect(() => {
    readBuild(file).then((r) => (r.ok ? setPlan(r.plan) : err(r)));
  }, [file]);
  const del = async () => {
    const r = await deleteBuild(file);
    if (!r.ok) { err(r); return; }
    toast("Білд видалено", file);
    onDeleted();
    closeModal?.();
  };
  return (
    <ModalRoot closeModal={closeModal}>
      <Focusable style={{ maxHeight: "70vh", overflowY: "auto", paddingRight: 6, color: BONE, background: "radial-gradient(ellipse at top, rgba(150,22,18,0.18), transparent 60%)" }}>
        {!plan ? (
          <div>Читаю…</div>
        ) : (
          <>
            <div style={{ fontFamily: SERIF, fontSize: 22, fontWeight: 700, color: GOLD, textShadow: "0 0 8px rgba(224,54,44,0.45)" }}>{plan.name || file}</div>
            <div style={{ height: 1, margin: "4px 0 6px", background: `linear-gradient(90deg, ${RED_HI}, transparent)` }} />
            <div style={muted}>
              {[plan.class, plan.author && `автор ${plan.author}`, `${plan.passives_total} пасивок`].filter(Boolean).join(" · ")}
            </div>
            {plan.description && <Card style={{ whiteSpace: "pre-wrap" }}>{plan.description}</Card>}
            {plan.skills.length > 0 && <H top={10}>Геми</H>}
            {plan.skills.map((s, i) => (
              <InfoRow key={i} style={card}>
                <div>
                  <b>{s.name}</b> <span style={muted}>· {lv(s.lv)}</span>
                </div>
                {s.supports.length > 0 && <div style={muted}>+ {s.supports.join(", ")}</div>}
                {s.note && <div style={{ marginTop: 3 }}>{s.note}</div>}
              </InfoRow>
            ))}
            {plan.passive_stages.length > 0 && <H top={10}>Пасивки за етапами</H>}
            {plan.passive_stages.map((p, i) => (
              <div key={i} style={{ ...muted, fontSize: 13 }}>
                {lv(p.lv)}: {p.count}
              </div>
            ))}
            {plan.passive_notes.map((n, i) => (
              <InfoRow key={i} style={card}>
                <span style={muted}>{lv(n.lv)} · </span>
                {n.note}
              </InfoRow>
            ))}
            {plan.gear.length > 0 && <H top={10}>Спорядження</H>}
            {plan.gear.map((g, i) => (
              <InfoRow key={i} style={card}>
                <b>{g.slot}</b> {g.unique && <span style={{ color: "#d9853b" }}>{g.unique}</span>} <span style={muted}>· {lv(g.lv)}</span>
                {g.note && <div>{g.note}</div>}
              </InfoRow>
            ))}
            <div style={{ ...muted, marginTop: 10 }}>
              У грі: дерево пасивок → Build Planner (зверху ліворуч) → вибери «{plan.name || file}». Гра підсвічує, що брати далі.
            </div>
            <Focusable style={{ display: "flex", gap: 8, marginTop: 10 }}>
              {plan.link && (
                <FButton style={{ ...dark, flex: 1 }} onClick={() => { closeModal?.(); openWeb(plan.link); }}>
                  Гайд автора
                </FButton>
              )}
              <FButton style={{ ...dark, flex: 1, borderColor: RED_HI }} onClick={del}>
                Видалити
              </FButton>
              <FButton style={{ ...primary, flex: 1 }} onClick={() => closeModal?.()}>
                Закрити
              </FButton>
            </Focusable>
          </>
        )}
      </Focusable>
    </ModalRoot>
  );
}

const SITES = [
  {
    name: "Mobalytics — найкращі білди",
    url: "https://mobalytics.gg/poe-2/builds",
    hint: "Угорі: клас, Starter / End Game, Verified. На сторінці білда — «Download Builds» і, якщо є, «Download Loot Filter Config». Плагін сам поставить усе в гру",
  },
  { name: "poe.ninja", url: "https://poe.ninja/poe2/builds", hint: "персонаж → Export → Build Planner — плагін підхопить файл" },
  { name: "Maxroll", url: "https://maxroll.gg/poe2/build-guides", hint: "лише читати гайд (сайт не дає файлів)" },
];

function BuildsTab({ st, reload }: { st: Status; reload: () => void }) {
  const [dl, setDl] = useState<DlItem[]>([]);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<Bundle | null>(null);
  const refreshDl = () => getDownloads(0).then((r) => r.ok && setDl(r.files)).catch(() => undefined);
  useEffect(() => {
    refreshDl();
    const f = (b: Bundle) => {
      setLast(b);
      reload();
      refreshDl();
    };
    bundleListeners.add(f);
    return () => {
      bundleListeners.delete(f);
    };
  }, []);
  const installAll = async () => {
    setBusy(true);
    const r = await importBundle(dl.map((d) => d.path)).catch((e) => ({ ok: false as const, error: String(e) }));
    setBusy(false);
    if (!r.ok) { err(r); return; }
    setLast(r);
    toast("Встановлено", bundleText(r));
    reload();
    refreshDl();
  };
  const open = (file: string) => showModal(<BuildView file={file} onDeleted={reload} />);
  return (
    <>
      <PanelSectionRow>
        <H top={4}>Знайти білд</H>
      </PanelSectionRow>
      {SITES.map((s, i) => (
        <PanelSectionRow key={s.name}>
          <FButton style={{ ...btn, ...(i === 0 ? primary : {}), textAlign: "left" }} onClick={() => openBuildSite(s.url)}>
            <div style={{ fontWeight: 700 }}>{s.name}</div>
            <div style={{ ...muted, color: i === 0 ? "#f0dcc0" : muted.color, whiteSpace: "normal" }}>{s.hint}</div>
          </FButton>
        </PanelSectionRow>
      ))}
      {last?.filter && (
        <PanelSectionRow>
          <FButton style={{ ...btn, ...primary }} onClick={(e: any) => copy(e, last.command, "Команду фільтра скопійовано")}>
            Фільтр під білд: копіювати {last.command}
          </FButton>
        </PanelSectionRow>
      )}
      {dl.length > 0 && (
        <>
          <PanelSectionRow>
            <H top={10}>Нове в Downloads</H>
          </PanelSectionRow>
          <PanelSectionRow>
            <Card>
              {dl.map((d) => (
                <div key={d.path} style={{ margin: "2px 0" }}>
                  {d.kind === "zip" ? "📦" : d.kind === "filter" ? "🔎" : "📜"} {d.name}
                  <span style={muted}>
                    {d.kind === "zip" ? ` · ${stages(d.builds?.length ?? 0)}` : d.kind === "filter" ? " · лут-фільтр" : d.class ? ` · ${d.class}` : ""}
                  </span>
                </div>
              ))}
            </Card>
          </PanelSectionRow>
          <PanelSectionRow>
            <FButton style={{ ...btn, ...primary }} disabled={busy} onClick={installAll}>
              {busy ? "Встановлюю…" : `Встановити все в гру (${dl.length})`}
            </FButton>
          </PanelSectionRow>
        </>
      )}
      {(st.tracked?.length ?? 0) > 0 && (
        <>
          <PanelSectionRow>
            <H top={10}>Оновлення білдів</H>
          </PanelSectionRow>
          {st.tracked!.map((t) => (
            <PanelSectionRow key={t.link}>
              <FButton
                style={{ ...btn, ...(t.due ? primary : {}), textAlign: "left" }}
                onClick={() => {
                  markChecked(t.link).then(reload).catch(() => undefined);
                  openBuildSite(t.link);
                }}
              >
                <div style={{ fontWeight: 700 }}>
                  {t.due ? "↻ Перевір оновлення: " : "↻ "}
                  {t.name}
                </div>
                <div style={{ ...muted, color: t.due ? "#f0dcc0" : muted.color, whiteSpace: "normal" }}>
                  {t.author && `${t.author} · `}
                  {t.host && `${t.host} · `}
                  {t.days === 0 ? "перевірено сьогодні" : `перевірено ${t.days} дн. тому`}
                  {" — відкриє сторінку білда; якщо там новіша версія, натисни Download, і плагін оновить білд у грі"}
                </div>
              </FButton>
            </PanelSectionRow>
          ))}
        </>
      )}
      <PanelSectionRow>
        <H top={10}>Білди в грі ({st.builds.length})</H>
      </PanelSectionRow>
      {st.builds.length === 0 && (
        <PanelSectionRow>
          <div style={muted}>Ще немає. Відкрий Mobalytics вище й натисни там «Download» — плагін сам перенесе білд у гру.</div>
        </PanelSectionRow>
      )}
      {st.builds.map((b) => (
        <PanelSectionRow key={b.file}>
          <FButton style={{ ...btn, textAlign: "left" }} onClick={() => open(b.file)}>
            <div style={{ fontWeight: 600 }}>{b.name}</div>
            {b.class && <div style={muted}>{b.class}</div>}
          </FButton>
        </PanelSectionRow>
      ))}
      <PanelSectionRow>
        <H top={10}>Інше</H>
      </PanelSectionRow>
      <PanelSectionRow>
        <TextField label="Пряме посилання на .build (https://…)" value={url} onChange={(e) => setUrl(e.target.value)} />
      </PanelSectionRow>
      <PanelSectionRow>
        <FButton
          style={btn}
          disabled={busy || !url.trim()}
          onClick={async () => {
            setBusy(true);
            const r = await importBuild(url.trim()).catch((e) => ({ ok: false as const, error: String(e) }));
            setBusy(false);
            if (!r.ok) { err(r); return; }
            setUrl("");
            toast("Білд додано в гру", `${r.build.name} — дерево пасивок → Build Planner`);
            reload();
          }}
        >
          {busy ? "Завантажую…" : "Додати за посиланням"}
        </FButton>
      </PanelSectionRow>
      <PanelSectionRow>
        <FButton style={btn} onClick={refreshDl}>
          Перевірити Downloads ще раз
        </FButton>
      </PanelSectionRow>
    </>
  );
}

// ------------------------------------------------------------------ вкладка «Похід»

/** Штраф досвіду PoE: безпечна різниця рівнів = 3 + рівень/16. */
function xpHint(char?: number | null, area?: number | null) {
  if (!char || !area) return null;
  const safe = 3 + Math.floor(char / 16);
  const d = char - area;
  if (Math.abs(d) <= safe) return { ok: true, text: `Досвід повний (зона ${area}, ти ${char})` };
  return d > 0
    ? { ok: false, text: `Ти переріс зону на ${d} — досвід урізано. Йди далі по сюжету` }
    : { ok: false, text: `Зона на ${-d} рівнів вища — досвід урізано й небезпечно` };
}

function CampaignTab() {
  const [c, setC] = useState<Client | null>(null);
  const visible = useQuickAccessVisible();
  useEffect(() => {
    if (!visible) return;
    const tick = () => clientState().then((r) => r.ok && setC(r));
    tick();
    const t = window.setInterval(tick, 5000);
    return () => window.clearInterval(t);
  }, [visible]);
  if (!c) return <PanelSectionRow><div style={muted}>Читаю журнал гри…</div></PanelSectionRow>;
  if (c.found && c.running === false)
    return (
      <PanelSectionRow>
        <div style={muted}>Гра не запущена. Під час гри тут: поточна зона, її рівень, твій рівень і чи не урізано досвід, смерті й шепоти цієї сесії.</div>
      </PanelSectionRow>
    );
  if (!c.found)
    return (
      <PanelSectionRow>
        <div style={muted}>Журнал гри (logs/Client.txt) ще не створено — запусти PoE2.</div>
      </PanelSectionRow>
    );
  const xp = xpHint(c.level, c.area_level);
  return (
    <>
      <PanelSectionRow>
        <Card>
          <div style={{ fontFamily: SERIF, fontWeight: 700, fontSize: 15, color: GOLD }}>{c.zone || "Зона невідома"}</div>
          <div>
            {c.area_level ? `Рівень зони ${c.area_level}` : ""}
            {c.char ? ` · ${c.char}${c.cls ? ` (${c.cls})` : ""}${c.level ? `, рівень ${c.level}` : ""}` : ""}
          </div>
          {xp && <div style={{ color: xp.ok ? GOOD : WARN, marginTop: 4 }}>{xp.text}</div>}
          <div style={{ ...muted, marginTop: 4 }}>Смертей за останній час у журналі: {c.deaths ?? 0}</div>
        </Card>
      </PanelSectionRow>
      {(c.whispers?.length ?? 0) > 0 && (
        <PanelSectionRow>
          <H top={8}>Шепоти</H>
        </PanelSectionRow>
      )}
      {c.whispers?.slice().reverse().map((w, i) => (
        <PanelSectionRow key={i}>
          <FButton style={{ ...btn, textAlign: "left" }} onClick={(e: any) => copy(e, `@${w.who} `, "Відповідь скопійовано")}>
            <div style={{ fontWeight: 600 }}>
              {w.who} <span style={muted}>{w.t?.slice(11, 16)}</span>
            </div>
            <div style={{ ...muted, whiteSpace: "normal" }}>{w.msg}</div>
          </FButton>
        </PanelSectionRow>
      ))}
      <PanelSectionRow>
        <Focusable style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 8 }}>
          {[["/hideout", "Схованка"], ["/exit", "До вибору героя"]].map(([cmd, label]) => (
            <FButton key={cmd} style={{ ...dark, flex: "1 1 45%", minWidth: 0, padding: "6px" }} onClick={(e: any) => copy(e, cmd)}>
              {label}
            </FButton>
          ))}
        </Focusable>
      </PanelSectionRow>
      <PanelSectionRow>
        <div style={{ ...muted, marginTop: 6 }}>Кнопки лише копіюють команду — вставляєш у чат сам. Плагін нічого не робить у грі.</div>
      </PanelSectionRow>
    </>
  );
}

// ------------------------------------------------------------------ вкладка «Ціни»

let pricesCache: Prices | null = null;

function PricesTab() {
  const [p, setP] = useState<Prices | null>(pricesCache);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const load = () => {
    if (busyRef.current) return;                 // не disabled: вимкнена кнопка скидає фокус
    busyRef.current = true;
    setBusy(true);
    setError("");
    getPrices("Currency")
      .then((r) => {
        if (r.ok) {
          pricesCache = r;
          setP(r);
        } else setError(r.error);
      })
      .catch((e) => setError(String(e)))
      .finally(() => {
        busyRef.current = false;
        setBusy(false);
      });
  };
  useEffect(() => {
    if (!pricesCache || Date.now() / 1000 - (pricesCache.t ?? 0) > 3600) load();
  }, []);
  const div = p?.rates?.divine ? Math.round(1 / p.rates.divine) : null;
  return (
    <>
      <PanelSectionRow>
        <FButton style={btn} onClick={load}>
          {busy ? "Оновлюю…" : "Оновити ціни"}
        </FButton>
      </PanelSectionRow>
      {error && (
        <PanelSectionRow>
          <div style={muted}>Немає даних: {error}</div>
        </PanelSectionRow>
      )}
      {!p && !error && (
        <PanelSectionRow>
          <div style={muted}>Завантажую з poe.ninja…</div>
        </PanelSectionRow>
      )}
      {p && (
        <>
          <PanelSectionRow>
            <Card>
              <div style={{ fontFamily: SERIF, fontWeight: 700, color: GOLD }}>{p.league}</div>
              {div && <div>1 Divine ≈ {div} Exalted</div>}
              <div style={muted}>
                Ціни в {p.primary}, джерело poe.ninja
                {p.t ? ` · оновлено ${new Date(p.t * 1000).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })}` : ""}
              </div>
            </Card>
          </PanelSectionRow>
          <PanelSectionRow>
            <Focusable flow-children="column" style={{ display: "flex", flexDirection: "column", width: "100%" }}>
              {p.lines.slice(0, 30).map((l) => (
                <InfoRow key={l.id} style={{ display: "flex", justifyContent: "space-between", fontSize: 13, padding: "5px 6px" }}>
                  <span>{l.name}</span>
                  <span>
                    {l.value >= 10 ? Math.round(l.value) : l.value.toFixed(2)}
                    {l.change != null && (
                      <span style={{ color: l.change >= 0 ? GOOD : RED_HI, marginLeft: 6, fontSize: 11 }}>
                        {l.change >= 0 ? "+" : ""}
                        {Math.round(l.change)}%
                      </span>
                    )}
                  </span>
                </InfoRow>
              ))}
            </Focusable>
          </PanelSectionRow>
        </>
      )}
    </>
  );
}

// ------------------------------------------------------------------ панель

const TABS: [string, string][] = [
  ["filter", "Фільтр"],
  ["builds", "Білди"],
  ["campaign", "Похід"],
  ["prices", "Ціни"],
];
let lastTab = "filter";

function Content() {
  const [st, setSt] = useState<Status | null>(null);
  const [error, setError] = useState("");
  const [tab, setTabState] = useState(lastTab);
  const rootRef = useRef<HTMLDivElement>(null);
  const tabsRef = useRef<HTMLDivElement>(null);
  const visible = useQuickAccessVisible();
  const reload = () =>
    getStatus()
      .then((r) => (r.ok ? (setSt(r), setError("")) : setError(r.error)))
      .catch((e) => setError(String(e)));
  useEffect(() => {
    if (visible) reload();
  }, [visible]);
  useGamepadScroll(rootRef, !!st, () => {
    const btns = tabsRef.current?.querySelectorAll<HTMLElement>("button, [tabindex]");
    return btns?.[Math.max(0, TABS.findIndex(([id]) => id === lastTab))] ?? null;
  });
  const setTab = (t: string) => {
    lastTab = t;
    setTabState(t);
  };
  return (
    <div
      ref={rootRef}
      style={{ background: "radial-gradient(ellipse at top, rgba(150,22,18,0.22), transparent 55%)", color: BONE }}
    >
      <PanelSection>
        <PanelSectionRow>
          <Focusable ref={tabsRef} style={{ display: "flex", gap: 4 }}>
            {TABS.map(([id, label]) => (
              <FButton
                key={id}
                onClick={() => setTab(id)}
                style={{
                  ...(tab === id ? primary : dark),
                  flex: 1,
                  minWidth: 0,
                  padding: "6px 2px",
                  fontSize: 12,
                  fontFamily: SERIF,
                }}
              >
                {label}
              </FButton>
            ))}
          </Focusable>
        </PanelSectionRow>
        {error && (
          <PanelSectionRow>
            <div style={{ color: RED_HI }}>{error}</div>
          </PanelSectionRow>
        )}
        {!st && !error && (
          <PanelSectionRow>
            <div style={muted}>Шукаю PoE2…</div>
          </PanelSectionRow>
        )}
        {st && !st.install && (
          <PanelSectionRow>
            <div style={muted}>Path of Exile 2 (Steam) не знайдено.</div>
          </PanelSectionRow>
        )}
        {st && tab === "filter" && <FilterTab st={st} reload={reload} />}
        {st && tab === "builds" && <BuildsTab st={st} reload={reload} />}
        {tab === "campaign" && <CampaignTab />}
        {tab === "prices" && <PricesTab />}
        <PanelSectionRow>
          <div style={{ ...muted, fontSize: 10, marginTop: 12, opacity: 0.7 }}>
            Неофіційний помічник, не пов'язаний із Grinding Gear Games. Фільтри — NeverSink (MIT), ціни — poe.ninja.
          </div>
        </PanelSectionRow>
      </PanelSection>
    </div>
  );
}

export default definePlugin(() => ({
  name: "PoE2 Companion",
  titleView: (
    <div className={staticClasses.Title} style={{ display: "flex", alignItems: "center", gap: "10px", paddingTop: 0 }}>
      <div
        style={{
          width: 30,
          height: 30,
          borderRadius: 9,
          background: "linear-gradient(135deg,#2a0504,#c0261d)",
          border: "1px solid #e0362c",
          boxShadow: "0 0 12px rgba(224,54,44,0.6)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <FaSkull size={15} color="#f6e7c9" />
      </div>
      <div style={{ fontWeight: 700, fontFamily: SERIF, color: GOLD, letterSpacing: "0.6px" }}>PoE2 Companion</div>
    </div>
  ),
  content: <Content />,
  icon: <FaSkull />,
  onDismount() {
    window.clearInterval(watchTimer);
    watchTimer = 0;
  },
}));
