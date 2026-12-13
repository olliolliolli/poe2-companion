import {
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
import { addEventListener, callable, definePlugin, removeEventListener, toaster } from "@decky/api";
import { useEffect, useMemo, useRef, useState } from "react";
import { FButton } from "./fbutton";
import { LANG, t } from "./i18n";
import bannerUrl from "../assets/banner.jpg";
import iconUrl from "../assets/icon.jpg";
import plateUrl from "../assets/plate.jpg";
import { useGamepadScroll } from "./scroll";

// ------------------------------------------------------------------ типи й виклики бекенда

type Res<T> = ({ ok: true } & T) | { ok: false; error: string };
type BuildSum = { file: string; name: string; class?: string; base?: string; author?: string; t?: number; path?: string; link?: string };
type FilterSt = { name?: string; installed: boolean; tag?: string; latest?: string | null; update?: boolean; strictness?: string; style?: string;
  game?: { selected: string; loaded: string }; custom?: { name: string; t: number };
  running?: boolean; active?: boolean; custom_active?: boolean; reload_needed?: boolean; switched?: string };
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
type Gem = { name: string; supports: string[]; from: number; to: number };
type Tracker = { build: string; level: number; now: Gem[]; soon: Gem[]; gear: { slot: string; unique: string; hint: string }[]; notes: string[];
  approx?: boolean; all?: { name: string; supports: string[] }[] };
type Guide = { act: number; tips: string[]; rewards: string[] };
type MapSum = { maps: number; avg_s: number | null; per_hour: number | null; deaths: number; checked_n: number; checked_ex: number;
  last: { name: string; level: number; dur: number | null; deaths: number; open: boolean }[] };
type FilterHint = { target: string; current: string; style: string; why: string };
type Client = {
  filter_hint?: FilterHint | null;
  overlay_on?: boolean;
  found: boolean; running?: boolean; town?: boolean; stage?: { name: string; file: string } | null; tracker?: Tracker | null;
  guide?: Guide | null; maps?: MapSum | null; level_guess?: boolean; zone?: string | null; area_level?: number | null; char?: string | null; cls?: string | null;
  level?: number | null; deaths?: number; whispers?: { t: string | null; who: string; msg: string }[];
};
type Prices = { league: string; primary: string; rates: Record<string, number>; t?: number; lines: { id: string; name: string; value: number; change: number | null }[] };

const getStatus = callable<[], Res<Status>>("status");
const refreshLatest = callable<[], Res<{ tag: string }>>("refresh_latest");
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

function plural(n: number, one: string, few: string, many: string) {
  const m10 = n % 10, m100 = n % 100;
  if (LANG !== "uk") return `${n} ${n === 1 ? one : many}`;
  const w = m10 === 1 && m100 !== 11 ? one : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? few : many;
  return `${n} ${w}`;
}

function stages(n: number) {
  return plural(n, t("етап"), t("етапи"), t("етапів"));
}

function updText(u: Upd[] | undefined) {
  return (u ?? [])
    .map((x) =>
      (x.new ? "" : x.changed || x.added ? t("«{name}» оновлено ({n} змінено). ", { name: x.name, n: stages(x.changed + x.added) }) : t("«{name}» — без змін, у тебе найновіша версія. ", { name: x.name })) +
      (x.stale?.length ? t("Старі етапи лишились у грі: {n} — видали їх у «Білди в грі». ", { n: x.stale.length }) : ""))
    .join("");
}

function bundleText(b: Bundle) {
  const n = b.builds.length;
  const u = updText(b.update);
  const filt = b.filter ? t("фільтр {f} — у грі: {cmd}", { f: b.filter, cmd: b.command }) : "";
  if (u) {
    const fresh = (b.update ?? []).some((x) => x.new) || b.builds.some((x) => !x.link);
    return u + (fresh ? t("{n} у Build Planner. ", { n: stages(n) }) : "") + filt;
  }
  return (n ? t("{n} білда → Build Planner", { n: stages(n) }) : "") + (b.filter ? (n ? "; " : "") + filt : "");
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
        if (/запусти PoE2|run PoE2 once/.test(b.error)) watchUntil = 0;     // далі чекати марно
        toast(t("PoE2 Companion: не вдалося встановити"), b.error);
        return;
      }
      toast(t("Встановлено з Downloads"), bundleText(b) + (b.errors?.length ? t(" (пропущено: {n})", { n: b.errors.length }) : ""));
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

const openWeb = (url: string) => {
  Navigation.NavigateToExternalWeb(url);
};

// ------------------------------------------------------------------ логотип і банер (малюнки користувача, assets/)

/** Кнопка плагіна в списку Decky: плашка на всю кнопку, темний камінь + багряна рамка, золотий фокус.
 *  Лише CSS, обмежений нашою кнопкою (:has(img.p2c-logo)) — інлайн-стиль перекрив би фокус Steam (.gpfocus), а клас кнопці
 *  Steam перемальовує. Назву Decky ховаємо (div без style), значок оновлення (NotificationBadge — div зі style) лишається.
 *  overflow на кнопці не чіпати: значок виступає за край. */
const P2C_BTN = `
button.DialogButton:has(> div > img.p2c-logo){padding:3px!important;border-radius:3px!important;
  background:linear-gradient(180deg,#2b1411,#160b0a)!important;
  box-shadow:inset 0 0 0 1px #5a1d18,0 0 6px rgba(120,16,12,.35)!important}
button.DialogButton.gpfocus:has(> div > img.p2c-logo),
button.DialogButton:active:has(> div > img.p2c-logo){
  background:linear-gradient(180deg,#e0362c,#6a0e0b)!important;
  box-shadow:0 0 0 2px #d4ad62,0 0 12px 3px rgba(224,54,44,.65)!important}
button.DialogButton:has(> div > img.p2c-logo)>div{justify-content:center!important}
button.DialogButton:has(> div > img.p2c-logo)>div>div:not([style]){display:none!important}
img.p2c-logo{display:block;width:100%;height:48px;object-fit:cover;border-radius:2px}`;

const LogoP = () => (
  <>
    <style>{P2C_BTN}</style>
    <img className="p2c-logo" src={plateUrl} alt="PoE2 Companion" draggable={false} />
  </>
);

/** Заголовок усередині плагіна: квадратна іконка + назва в один рядок. */
const LogoTitle = () => (
  <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
    <img
      src={iconUrl}
      style={{ width: 28, height: 28, flex: "0 0 auto", borderRadius: 6, border: "1px solid #e0362c", boxShadow: "0 0 8px rgba(224,54,44,0.55)" }}
    />
    <div style={{ fontWeight: 700, fontFamily: SERIF, color: GOLD, fontSize: 18, whiteSpace: "nowrap", letterSpacing: "0.3px" }}>PoE2 Companion</div>
  </div>
);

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
const lv = (x: [number, number]) => (x[0] <= 1 && x[1] >= 100 ? t("весь час") : x[1] >= 100 ? t("з {a} рівня", { a: x[0] }) : t("рівні {a}–{b}", { a: x[0], b: x[1] }));

type PlugUpd = { current: string; version: string; build: number; url: string; sha256: string; newer: boolean };
const checkUpdate = callable<[], Res<PlugUpd>>("check_update");

/** Перевірка оновлень: найсвіжіший реліз на GitHub; якщо новіший — стандартне вікно встановлення Decky. */
function UpdateButton() {
  const [busy, setBusy] = useState(false);
  const [upd, setUpd] = useState<PlugUpd | null>(null);
  const install = (u: PlugUpd) =>
    (window as any).DeckyBackend?.call("utilities/install_plugin", u.url, "PoE2 Companion", u.version, u.sha256, 2);
  const check = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const r = await checkUpdate();
      if (!r.ok) {
        toast("PoE2 Companion", t("Не вдалося перевірити оновлення: {e}", { e: r.error }));
        return;
      }
      setUpd(r);
      if (r.newer) install(r);
      else toast("PoE2 Companion", t("У тебе найновіша версія {v}", { v: r.current }));
    } catch (e) {
      toast("PoE2 Companion", String((e as any)?.message ?? e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <PanelSectionRow>
      <FButton style={{ ...btn, marginTop: 14, ...(upd?.newer ? primary : {}) }} onClick={() => (upd?.newer ? install(upd) : check())}>
        {busy
          ? t("Перевіряю…")
          : upd?.newer
            ? t("Оновити до {v}", { v: upd.version })
            : t("Перевірити оновлення")}
        {upd && !upd.newer && <span style={muted}> {t("· найновіша")}</span>}
      </FButton>
    </PanelSectionRow>
  );
}

type Opt = { data: string; label: string };

/** Вікно вибору у стилі плагіна (стандартний Dropdown Steam не перефарбовується — меню відкривається в іншому вікні). */
function PickModal({ title, options, value, onPick, closeModal }: { title: string; options: Opt[]; value: string; onPick: (v: string) => void; closeModal?: () => void }) {
  return (
    <ModalRoot closeModal={closeModal}>
      <Focusable
        style={{
          ...card,
          margin: 0,
          maxHeight: "70vh",
          overflowY: "auto",
          background: "linear-gradient(180deg, rgba(46,14,12,0.96), rgba(15,10,9,0.96))",
        }}
      >
        <div style={{ fontFamily: SERIF, fontWeight: 700, color: GOLD, fontSize: 16, marginBottom: 6 }}>{title}</div>
        {options.map((o) => (
          <FButton
            key={o.data}
            preferredFocus={o.data === value}
            style={{ ...btn, ...(o.data === value ? primary : {}), textAlign: "left", display: "flex", justifyContent: "space-between" }}
            onClick={() => {
              onPick(o.data);
              closeModal?.();
            }}
          >
            <span>{o.label}</span>
            {o.data === value && <span style={{ color: GOLD }}>✓</span>}
          </FButton>
        ))}
      </Focusable>
    </ModalRoot>
  );
}

/** Випадаючий список у кольорах плагіна: назва ліворуч, значення праворуч, ▾. */
function PSelect({ label, value, options, onChange }: { label: string; value: string; options: Opt[]; onChange: (v: string) => void }) {
  const cur = options.find((o) => o.data === value)?.label ?? value;
  return (
    <FButton
      style={{ ...btn, display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, textAlign: "left" }}
      onClick={() => showModal(<PickModal title={label} options={options} value={value} onPick={onChange} />)}
    >
      <span style={{ fontFamily: SERIF, fontWeight: 700, color: GOLD, flex: "0 0 auto" }}>{label}</span>
      <span style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{cur}</span>
        <span style={{ color: RED_HI, fontSize: 11 }}>▼</span>
      </span>
    </FButton>
  );
}

/** Перемикач у кольорах PoE2: багряна доріжка й золотий бігунок, коли увімкнено; фокус — як у наших кнопок. */
function PToggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <FButton
      style={{ ...btn, display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, textAlign: "left" }}
      onClick={() => onChange(!checked)}
    >
      <span style={{ fontFamily: SERIF, fontWeight: 700, color: checked ? GOLD : BONE }}>{label}</span>
      <span
        style={{
          position: "relative",
          flex: "0 0 auto",
          width: 44,
          height: 22,
          borderRadius: 11,
          background: checked ? `linear-gradient(180deg, ${RED_HI}, #6a0e0b)` : "linear-gradient(180deg, #1a0d0b, #2b1411)",
          border: `1px solid ${checked ? GOLD : "#5a1d18"}`,
          boxShadow: checked ? "0 0 8px rgba(224,54,44,0.7), inset 0 1px 2px rgba(0,0,0,0.5)" : "inset 0 1px 3px rgba(0,0,0,0.8)",
          transition: "background 0.15s, border-color 0.15s",
        }}
      >
        <span
          style={{
            position: "absolute",
            top: 2,
            left: checked ? 24 : 2,
            width: 16,
            height: 16,
            borderRadius: "50%",
            background: checked ? `radial-gradient(circle at 35% 35%, #f6e7c9, ${GOLD} 60%, #8a6a2e)` : "radial-gradient(circle at 35% 35%, #8b7d6a, #4a3f35)",
            boxShadow: "0 1px 3px rgba(0,0,0,0.8)",
            transition: "left 0.15s",
          }}
        />
      </span>
    </FButton>
  );
}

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
  "0-SOFT": "0 · М'який",
  "1-REGULAR": "1 · Звичайний",
  "2-SEMI-STRICT": "2 · Напівстрогий",
  "3-STRICT": "3 · Строгий",
  "4-VERY-STRICT": "4 · Дуже строгий",
  "5-UBER-STRICT": "5 · Убер",
  "6-UBER-PLUS-STRICT": "6 · Убер+",
};

// Вибір строгості / стилю живе поза компонентом (з підпискою): випадний список Steam відкривається
// в окремому вікні, Decky ховає й заново монтує вміст меню — локальний стан скидався б на «Звичайний»
const filterChoice = { strict: "", style: "" };
const choiceSubs = new Set<() => void>();
const setChoice = (p: Partial<typeof filterChoice>) => {
  Object.assign(filterChoice, p);
  choiceSubs.forEach((f) => f());
};
function useChoice() {
  const [, force] = useState(0);
  useEffect(() => {
    const f = () => force((x) => x + 1);
    choiceSubs.add(f);
    return () => {
      choiceSubs.delete(f);
    };
  }, []);
  return filterChoice;
}

const nsName = (sx: string, sy: string) =>
  sy === "DEFAULT" ? `NeverSink's filter 2 - ${sx}` : `NeverSink's filter 2 - ${sx} (${sy.toLowerCase()})`;
const noExt = (x: string) => x.replace(/\.filter$/i, "");

function FilterTab({ st, reload }: { st: Status; reload: () => void }) {
  const [opts, setOpts] = useState<{ strictness: string[]; styles: string[] } | null>(null);
  const ch = useChoice();
  const f = st.filter;
  const strict = ch.strict || f.strictness || "1-REGULAR";
  const style = ch.style || f.style || "DEFAULT";
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);            // не disabled: вимкнена кнопка скидає фокус геймпада
  useEffect(() => {
    filterOptions().then((r) => r.ok && setOpts(r));
  }, []);
  const strictOpts = useMemo(
    () => (opts?.strictness || Object.keys(STRICT_UA)).map((x) => ({ data: x, label: STRICT_UA[x] ? t(STRICT_UA[x]) : x })),
    [opts],
  );
  const styleOpts = useMemo(
    () => (opts?.styles || ["DEFAULT"]).map((x) => ({ data: x, label: x === "DEFAULT" ? t("Стандартний") : x[0] + x.slice(1).toLowerCase() })),
    [opts],
  );
  const chosen = nsName(strict, style);
  const differs = f.installed && (strict !== f.strictness || style !== f.style);
  const run = async (fn: () => Promise<void>) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      await fn();
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };
  const install = (s: string = strict, sty: string = style) =>
    run(async () => {
      if (!st.docs) {
        toast("PoE2 Companion", t("Спершу один раз запусти PoE2 — гра створить свої теки"));
        return;
      }
      const r = await installFilter(s, sty).catch((e) => ({ ok: false as const, error: String(e) }));
      if (!r.ok) { err(r); return; }
      if (s !== strict || sty !== style) setChoice({ strict: s, style: sty });
      const nm = r.name || nsName(s, sty);
      const body = r.switch === "switched"
        ? t("У грі тепер «{nm}» — діятиме з наступного запуску", { nm })
        : r.switch === "pending"
          ? t("Гра зараз використовує попередній фільтр — вибери «{nm}» в Options → Game → Item Filter (або плагін перемкне сам, коли закриєш гру)", { nm })
          : f.active || !f.installed && !f.game?.selected
            ? f.running ? t("Гра візьме оновлення після перезапуску або повторного вибору фільтра в Options → Game → Item Filter") : t("Гра візьме його при наступному запуску")
            : f.running ? t("У грі: Options → Game → Item Filter → {nm}", { nm }) : t("Натисни «Зробити активним у грі» — або вибери «{nm}» в Options → Game → Item Filter", { nm });
      toast(t("«{nm}» встановлено", { nm }), body);
      reload();
    });
  const activate = (which: string) =>
    run(async () => {
      const r = await activateFilter(which).catch((e) => ({ ok: false as const, error: String(e) }));
      if (!r.ok) { err(r); return; }
      toast(t("Фільтр вибрано в грі"), t("«{which}» — діятиме з наступного запуску PoE2", { which }));
      reload();
    });
  const name = f.name || chosen;
  const okHint = (h?: FilterHint | null) => (h && !hintSkipped().includes(h.target) ? h : null);
  const [hint, setHint] = useState<FilterHint | null>(okHint(nowCache?.filter_hint));
  useEffect(() => {
    clientState().then((r) => r.ok && setHint(okHint(r.filter_hint))).catch(() => undefined);
  }, [f.strictness]);
  return (
    <>
      {hint && (
        <PanelSectionRow>
          <Card style={{ border: `1px solid ${GOLD}` }}>
            <div style={{ fontFamily: SERIF, fontWeight: 700, color: GOLD }}>{t("Час підняти строгість фільтра")}</div>
            <div style={{ marginTop: 4 }}>
              {t("{why}: зараз {cur}, радимо {target}.", { why: hint.why, cur: t(STRICT_UA[hint.current] || hint.current), target: t(STRICT_UA[hint.target] || hint.target) })}
            </div>
          </Card>
        </PanelSectionRow>
      )}
      {hint && (
        <PanelSectionRow>
          <FButton style={{ ...btn, ...primary }} onClick={() => install(hint.target, hint.style)}>
            {busy ? t("Завантажую…") : t("Встановити {target}", { target: t(STRICT_UA[hint.target] || hint.target) })}
          </FButton>
        </PanelSectionRow>
      )}
      {hint && (
        <PanelSectionRow>
          <FButton style={btn} onClick={() => { skipHint(hint.target); setHint(null); }}>
            {t("Не зараз")}
          </FButton>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <Card>
          <div style={{ fontFamily: SERIF, fontWeight: 700, color: GOLD, letterSpacing: "0.8px" }}>{t("Лут-фільтр NeverSink")}</div>
          {f.installed ? (
            <div>
              {t("Встановлено «{name}» · {tag}", { name: f.name, tag: f.tag })}
              {f.update && <div style={{ color: WARN, marginTop: 4 }}>{t("Є новіша версія {v} — натисни «Оновити»", { v: f.latest })}</div>}
            </div>
          ) : (
            <div style={muted}>{t("Ще не встановлено")}{f.latest ? t(". Найновіша версія: {v}", { v: f.latest }) : ""}</div>
          )}
          {f.reload_needed && (
            <div style={{ color: WARN, marginTop: 6 }}>{t("Оновлено під час гри — перезапусти гру")}</div>
          )}
          {f.game?.selected ? (
            <div style={{ marginTop: 6, color: f.game.loaded === f.game.selected ? GOOD : WARN }}>
              {t("У грі зараз: {f}", { f: noExt(f.game.selected) })}
              {f.game.loaded === f.game.selected ? " ✓" : t(" — перезапусти гру")}
            </div>
          ) : (
            <div style={{ ...muted, marginTop: 6 }}>{t("У грі фільтр ще не вибрано: Options → Game → Item Filter")}</div>
          )}
          {f.custom?.name && <div style={{ ...muted, marginTop: 2 }}>{t("Фільтр під білд: {name}", { name: f.custom.name })}</div>}
        </Card>
      </PanelSectionRow>
      <PanelSectionRow>
        <PSelect label={t("Строгість")} value={strict} options={strictOpts} onChange={(v) => setChoice({ strict: v })} />
      </PanelSectionRow>
      <PanelSectionRow>
        <PSelect label={t("Стиль")} value={style} options={styleOpts} onChange={(v) => setChoice({ style: v })} />
      </PanelSectionRow>
      <PanelSectionRow>
        <FButton style={{ ...btn, ...primary }} onClick={() => install()}>
          {busy ? t("Завантажую…") : !f.installed ? t("Встановити фільтр") : differs ? t("Встановити вибраний") : f.update ? t("Оновити фільтр") : t("Перевстановити")}
        </FButton>
      </PanelSectionRow>
      {f.installed && !f.active && !f.running && (
        <PanelSectionRow>
          <FButton style={{ ...btn, ...(f.custom_active ? {} : primary) }} onClick={() => activate(name)}>
            {t("Зробити «{name}» активним", { name })}
          </FButton>
        </PanelSectionRow>
      )}
      {f.custom?.name && !f.custom_active && !f.running && (
        <PanelSectionRow>
          <FButton style={{ ...btn, ...primary }} onClick={() => activate(f.custom!.name)}>
            {t("Активувати фільтр під білд")}
          </FButton>
        </PanelSectionRow>
      )}
      {f.running && !f.active && f.installed && (
        <PanelSectionRow>
          <div style={{ ...muted, marginTop: 4 }}>{t("У грі: Options → Game → Item Filter")}</div>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <div style={{ ...muted, marginTop: 6 }}>
          {t("Строгість: кампанія 0–1, кінець кампанії 2, мапи 3, 80+ — 4.")}{!st.docs && t(" Спершу запусти PoE2.")}
        </div>
      </PanelSectionRow>
      <UpdateButton />
      <PanelSectionRow>
        <FButton
          style={{
            ...btn,
            marginTop: 14,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: 8,
            background: "linear-gradient(180deg, #3a1a0e, #1a0b08)",
            border: `1px solid ${GOLD}`,
            boxShadow: "inset 0 0 10px rgba(0,0,0,0.6), 0 0 6px rgba(212,173,98,0.25)",
          }}
          onClick={() => Navigation.NavigateToExternalWeb("https://buymeacoffee.com/darthrev1")}
        >
          <span style={{ fontSize: 16 }}>☕</span>
          <span style={{ fontFamily: SERIF, fontWeight: 700, color: GOLD }}>Buy Me a Coffee</span>
          <span style={muted}>{t("· підтримати автора")}</span>
        </FButton>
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
    toast(t("Білд видалено"), file);
    onDeleted();
    closeModal?.();
  };
  return (
    <ModalRoot closeModal={closeModal}>
      <Focusable style={{ maxHeight: "70vh", overflowY: "auto", paddingRight: 6, color: BONE, background: "radial-gradient(ellipse at top, rgba(150,22,18,0.18), transparent 60%)" }}>
        {!plan ? (
          <div>{t("Читаю…")}</div>
        ) : (
          <>
            <div style={{ fontFamily: SERIF, fontSize: 22, fontWeight: 700, color: GOLD, textShadow: "0 0 8px rgba(224,54,44,0.45)" }}>{plan.name || file}</div>
            <div style={{ height: 1, margin: "4px 0 6px", background: `linear-gradient(90deg, ${RED_HI}, transparent)` }} />
            <div style={muted}>
              {[plan.class, plan.author && t("автор {a}", { a: plan.author }), t("{n} пасивок", { n: plan.passives_total })].filter(Boolean).join(" · ")}
            </div>
            {plan.description && <Card style={{ whiteSpace: "pre-wrap" }}>{plan.description}</Card>}
            {plan.skills.length > 0 && <H top={10}>{t("Геми")}</H>}
            {plan.skills.map((s, i) => (
              <InfoRow key={i} style={card}>
                <div>
                  <b>{s.name}</b> <span style={muted}>· {lv(s.lv)}</span>
                </div>
                {s.supports.length > 0 && <div style={muted}>+ {s.supports.join(", ")}</div>}
                {s.note && <div style={{ marginTop: 3 }}>{s.note}</div>}
              </InfoRow>
            ))}
            {plan.passive_stages.length > 0 && <H top={10}>{t("Пасивки за етапами")}</H>}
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
            {plan.gear.length > 0 && <H top={10}>{t("Спорядження")}</H>}
            {plan.gear.map((g, i) => (
              <InfoRow key={i} style={card}>
                <b>{g.slot}</b> {g.unique && <span style={{ color: "#d9853b" }}>{g.unique}</span>} <span style={muted}>· {lv(g.lv)}</span>
                {g.note && <div>{g.note}</div>}
              </InfoRow>
            ))}
            <div style={{ ...muted, marginTop: 10 }}>
              {t("У грі: дерево пасивок → Build Planner (зверху ліворуч) → вибери «{name}». Гра підсвічує, що брати далі.", { name: plan.name || file })}
            </div>
            <Focusable style={{ display: "flex", gap: 8, marginTop: 10 }}>
              {plan.link && (
                <FButton style={{ ...dark, flex: 1 }} onClick={() => { closeModal?.(); openWeb(plan.link); }}>
                  {t("Гайд автора")}
                </FButton>
              )}
              <FButton style={{ ...dark, flex: 1, borderColor: RED_HI }} onClick={del}>
                {t("Видалити")}
              </FButton>
              <FButton style={{ ...primary, flex: 1 }} onClick={() => closeModal?.()}>
                {t("Закрити")}
              </FButton>
            </Focusable>
          </>
        )}
      </Focusable>
    </ModalRoot>
  );
}

// ------------------------------------------------------------------ «Білди в грі» за класами

const openClasses = new Set<string>();      // поза компонентом: Decky перемонтовує вміст меню

/** Етапи одного білда (одне посилання на сайт або спільна назва) — разом. */
function groupBuilds(list: BuildSum[]) {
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
    return { title, items: items.sort((a, b) => stageOrder(a.name) - stageOrder(b.name)) };
  });
}

function stageOrder(n: string) {
  const m = /Lvl\s*(\d+)/i.exec(n);
  if (m) return Number(m[1]);
  if (/^Act\s*(\d+)/i.test(n)) return Number(/\d+/.exec(n)![0]);
  if (/^Early Endgame/i.test(n)) return 900;
  if (/^Endgame/i.test(n)) return 950;
  return 500;
}

function BuildsByClass({ builds, open }: { builds: BuildSum[]; open: (file: string) => void }) {
  const [, force] = useState(0);
  const classes = new Map<string, BuildSum[]>();
  for (const b of builds) {
    const c = b.base || "Без класу";
    classes.set(c, [...(classes.get(c) ?? []), b]);
  }
  const sorted = [...classes.entries()].sort(([a], [b]) => (a === "Без класу" ? 1 : b === "Без класу" ? -1 : a.localeCompare(b)));
  return (
    <>
      {sorted.map(([cls, list]) => {
        const on = openClasses.has(cls);
        const groups = groupBuilds(list);
        const ascs = [...new Set(list.map((b) => b.class).filter(Boolean))].join(", ");
        return (
          <div key={cls}>
            <PanelSectionRow>
              <FButton
                style={{ ...btn, ...(on ? primary : {}), textAlign: "left" }}
                onClick={() => {
                  on ? openClasses.delete(cls) : openClasses.add(cls);
                  force((x) => x + 1);
                }}
              >
                <div style={{ fontWeight: 700 }}>
                  {on ? "▾" : "▸"} {cls === "Без класу" ? t("Без класу") : cls} · {plural(groups.length, t("білд"), t("білди"), t("білдів"))}
                </div>
                {ascs && <div style={{ ...muted, color: on ? "#f0dcc0" : muted.color }}>{ascs}</div>}
              </FButton>
            </PanelSectionRow>
            {on &&
              groups.map((g) =>
                g.items.length === 1 ? (
                  <PanelSectionRow key={g.items[0].file}>
                    <div style={{ paddingLeft: 12 }}>
                      <FButton style={{ ...btn, textAlign: "left" }} onClick={() => open(g.items[0].file)}>
                        <div style={{ fontWeight: 600 }}>{g.items[0].name}</div>
                        {g.items[0].author && <div style={muted}>{g.items[0].author}</div>}
                      </FButton>
                    </div>
                  </PanelSectionRow>
                ) : (
                  <div key={g.title + g.items[0].file}>
                    <PanelSectionRow>
                      <div style={{ marginLeft: 12, marginTop: 6, color: GOLD, fontFamily: SERIF, fontWeight: 700 }}>
                        {g.title} <span style={muted}>· {stages(g.items.length)}{g.items[0].author ? ` · ${g.items[0].author}` : ""}</span>
                      </div>
                    </PanelSectionRow>
                    {g.items.map((b) => (
                      <PanelSectionRow key={b.file}>
                        <div style={{ paddingLeft: 12 }}>
                          <FButton style={{ ...btn, textAlign: "left", padding: "6px 10px" }} onClick={() => open(b.file)}>
                            {b.name.split(" - ")[0]}
                          </FButton>
                        </div>
                      </PanelSectionRow>
                    ))}
                  </div>
                ),
              )}
          </div>
        );
      })}
    </>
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
  const busyRef = useRef(false);
  const installAll = async () => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    const r = await importBundle(dl.map((d) => d.path)).catch((e) => ({ ok: false as const, error: String(e) }));
    busyRef.current = false;
    setBusy(false);
    if (!r.ok) { err(r); return; }
    setLast(r);
    toast(t("Встановлено"), bundleText(r));
    reload();
    refreshDl();
  };
  const open = (file: string) => showModal(<BuildView file={file} onDeleted={reload} />);
  return (
    <>
      <PanelSectionRow>
        <H top={4}>{t("Знайти білд")}</H>
      </PanelSectionRow>
      {SITES.map((s, i) => (
        <PanelSectionRow key={s.name}>
          <FButton style={{ ...btn, ...(i === 0 ? primary : {}), textAlign: "left" }} onClick={() => openBuildSite(s.url)}>
            <div style={{ fontWeight: 700 }}>{t(s.name)}</div>
            <div style={{ ...muted, color: i === 0 ? "#f0dcc0" : muted.color, whiteSpace: "normal" }}>{t(s.hint)}</div>
          </FButton>
        </PanelSectionRow>
      ))}
      <NowCard />
      <OverlayCard />
      {last?.filter && !st.filter.custom_active && !st.filter.running && (
        <PanelSectionRow>
          <FButton
            style={{ ...btn, ...primary }}
            onClick={async () => {
              const r = await activateFilter(last.filter!).catch((e) => ({ ok: false as const, error: String(e) }));
              if (!r.ok) { err(r); return; }
              toast(t("Фільтр під білд вибрано в грі"), t("«{f}» — діятиме з наступного запуску PoE2", { f: last.filter }));
              reload();
            }}
          >
            {t("Увімкнути фільтр під білд у грі: «{f}»", { f: last.filter })}
          </FButton>
        </PanelSectionRow>
      )}
      {dl.length > 0 && (
        <>
          <PanelSectionRow>
            <H top={10}>{t("Нове в Downloads")}</H>
          </PanelSectionRow>
          <PanelSectionRow>
            <Card>
              {dl.map((d) => (
                <div key={d.path} style={{ margin: "2px 0" }}>
                  {d.kind === "zip" ? "📦" : d.kind === "filter" ? "🔎" : "📜"} {d.name}
                  <span style={muted}>
                    {d.kind === "zip" ? ` · ${stages(d.builds?.length ?? 0)}` : d.kind === "filter" ? t(" · лут-фільтр") : d.class ? ` · ${d.class}` : ""}
                  </span>
                </div>
              ))}
            </Card>
          </PanelSectionRow>
          <PanelSectionRow>
            <FButton style={{ ...btn, ...primary }} onClick={installAll}>
              {busy ? t("Встановлюю…") : t("Встановити все в гру ({n})", { n: dl.length })}
            </FButton>
          </PanelSectionRow>
        </>
      )}
      {(st.tracked?.length ?? 0) > 0 && (
        <>
          <PanelSectionRow>
            <H top={10}>{t("Оновлення білдів")}</H>
          </PanelSectionRow>
          {st.tracked!.map((tr) => (
            <PanelSectionRow key={tr.link}>
              <FButton
                style={{ ...btn, ...(tr.due ? primary : {}), textAlign: "left" }}
                onClick={() => {
                  markChecked(tr.link).then(reload).catch(() => undefined);
                  openBuildSite(tr.link);
                }}
              >
                <div style={{ fontWeight: 700 }}>
                  {tr.due ? t("↻ Перевір оновлення: ") : "↻ "}
                  {tr.name}
                </div>
                <div style={{ ...muted, color: tr.due ? "#f0dcc0" : muted.color, whiteSpace: "normal" }}>
                  {tr.author && `${tr.author} · `}
                  {tr.host && `${tr.host} · `}
                  {tr.days === 0 ? t("перевірено сьогодні") : t("перевірено {n} дн. тому", { n: tr.days })}
                  {t(" — відкриє сторінку білда; якщо там новіша версія, натисни Download, і плагін оновить білд у грі")}
                </div>
              </FButton>
            </PanelSectionRow>
          ))}
        </>
      )}
      <PanelSectionRow>
        <H top={10}>{t("Білди в грі ({n})", { n: st.builds.length })}</H>
      </PanelSectionRow>
      {st.builds.length === 0 && (
        <PanelSectionRow>
          <div style={muted}>{t("Ще немає. Відкрий Mobalytics вище й натисни там «Download» — плагін сам перенесе білд у гру.")}</div>
        </PanelSectionRow>
      )}
      <BuildsByClass builds={st.builds} open={open} />
      <PanelSectionRow>
        <H top={10}>{t("Інше")}</H>
      </PanelSectionRow>
      <PanelSectionRow>
        <TextField label={t("Пряме посилання на .build (https://…)")} value={url} onChange={(e) => setUrl(e.target.value)} />
      </PanelSectionRow>
      <PanelSectionRow>
        <FButton
          style={btn}
          onClick={async () => {
            if (busyRef.current || !url.trim()) return;
            busyRef.current = true;
            setBusy(true);
            const r = await importBuild(url.trim()).catch((e) => ({ ok: false as const, error: String(e) }));
            busyRef.current = false;
            setBusy(false);
            if (!r.ok) { err(r); return; }
            setUrl("");
            toast(t("Білд додано в гру"), t("{name} — дерево пасивок → Build Planner", { name: r.build.name }));
            reload();
          }}
        >
          {busy ? t("Завантажую…") : t("Додати за посиланням")}
        </FButton>
      </PanelSectionRow>
      <PanelSectionRow>
        <FButton style={btn} onClick={refreshDl}>
          {t("Перевірити Downloads ще раз")}
        </FButton>
      </PanelSectionRow>
    </>
  );
}

// ------------------------------------------------------------------ вкладка «Похід»

/** Штраф досвіду PoE: безпечна різниця рівнів = 3 + рівень/16 (для PoE2 — орієнтовно). */
function xpHint(char?: number | null, area?: number | null, town?: boolean) {
  if (!char || !area || town) return null;
  const safe = 3 + Math.floor(char / 16);
  const d = char - area;
  if (Math.abs(d) <= safe) return { ok: true, text: t("Досвід повний (зона {a}, ти {c})", { a: area, c: char }) };
  return d > 0
    ? { ok: false, text: t("Ти переріс зону на {d} — досвід урізано. Йди далі по сюжету", { d }) }
    : { ok: false, text: t("Зона на {d} рівнів вища — досвід урізано й небезпечно", { d: -d }) };
}

let nowCache: Client | null = null;

/** Строгості, від яких відмовились кнопкою «Не зараз» у картці рекомендації. */
function hintSkipped(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem("p2c_fhint_skip") || "[]");
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
}
function skipHint(target: string) {
  try {
    localStorage.setItem("p2c_fhint_skip", JSON.stringify([...hintSkipped().filter((x) => x !== target), target].slice(-10)));
  } catch {
    /* без пам'яті — лише до перезапуску */
  }
}

type OvlSt = { enabled: boolean; pos: string; scale: number; running: boolean; perf: boolean; r4: boolean; hidden?: boolean };
const overlaySettings = callable<[], Res<OvlSt>>("overlay_settings");
const setOverlay = callable<[string, unknown], Res<OvlSt>>("set_overlay");
const SCALES: [number, string][] = [[0.85, "дрібна"], [1, "звичайна"], [1.2, "велика"]];

function OverlayCard() {
  const [o, setO] = useState<OvlSt | null>(null);
  const visible = useQuickAccessVisible();
  useEffect(() => {
    if (!visible) return;
    overlaySettings().then((r) => r.ok && setO(r)).catch(() => undefined);
  }, [visible]);
  const set = (k: string, v: unknown) =>
    setOverlay(k, v)
      .then((r) => r.ok && setO((p) => ({ ...(p as OvlSt), ...r })))
      .catch(() => undefined);
  const [busy, setBusy] = useState(false);
  const toggleR4 = async () => {
    if (busy || !o) return;
    setBusy(true);
    try {
      if (o.r4) {
        const r = await unbindR4();
        toast(t("R4 повернуто"), r === "changed" ? t("Прив'язку ти змінив сам — її не чіпав") : t("Кнопка знову робить те, що й раніше"));
      } else {
        const r = await bindR4();
        toast(t("R4 перемикає оверлей"), r === "already" ? t("Уже було налаштовано") : t("У грі натисни R4 — оверлей сховається або з'явиться"));
      }
    } catch (e) {
      toast("PoE2 Companion", String((e as any)?.message ?? e));
    } finally {
      setBusy(false);
      overlaySettings().then((r) => r.ok && setO(r)).catch(() => undefined);
    }
  };
  if (!o) return null;
  const nextScale = SCALES[(SCALES.findIndex(([v]) => v === o.scale) + 1) % SCALES.length] ?? SCALES[1];
  const curScale = (SCALES.find(([v]) => v === o.scale) ?? SCALES[1])[1];
  return (
    <>
      <PanelSectionRow>
        <H top={10}>{t("Оверлей")}</H>
      </PanelSectionRow>
      <PanelSectionRow>
        <div style={{ ...muted, marginBottom: 2 }}>
          {t("Під час гри в кутку екрана видно: де ти зараз (акт, зона чи мапа), порада для зони, які геми потрібні на твоєму рівні й що буде далі. Дотики й кнопки проходять крізь оверлей, ховається, лише коли ти виходиш з гри в бібліотеку Steam. Лічильник FPS Steam, якщо увімкнений, показується разом з оверлеєм.")}
        </div>
      </PanelSectionRow>
      <PanelSectionRow>
        <PToggle label={t("Оверлей у грі")} checked={o.enabled} onChange={(v) => set("enabled", v)} />
      </PanelSectionRow>
      <PanelSectionRow>
        <FButton style={{ ...btn, ...(o.r4 ? {} : primary) }} onClick={toggleR4}>
          {busy ? t("Налаштовую…") : o.r4 ? t("Прибрати прив'язку R4") : t("Налаштувати R4 для оверлею")}
        </FButton>
      </PanelSectionRow>
      <PanelSectionRow>
        <div style={{ ...muted, marginBottom: 2 }}>
          {t("R4 ховає й повертає оверлей до кінця поточної гри; тумблер вище — постійне налаштування. Що було на R4 раніше (зараз — кнопка A), плагін збереже й поверне кнопкою «Прибрати прив'язку R4».")}
        </div>
      </PanelSectionRow>
      {o.enabled && o.hidden && (
        <PanelSectionRow>
          <div style={{ ...muted, color: GOLD }}>{t("Оверлей сховано кнопкою R4 — з'явиться після R4 або в наступній грі.")}</div>
        </PanelSectionRow>
      )}
      {o.enabled && o.perf && (
        <PanelSectionRow>
          <div style={{ ...muted, color: GOLD }}>{t("Лічильник FPS Steam увімкнений — панель показує його разом із собою.")}</div>
        </PanelSectionRow>
      )}
      {o.enabled && (
        <>
          <PanelSectionRow>
            <FButton style={btn} onClick={() => set("pos", o.pos === "right" ? "left" : "right")}>
              {t("Місце: {p}", { p: o.pos === "right" ? t("праворуч") : t("ліворуч") })}
            </FButton>
          </PanelSectionRow>
          <PanelSectionRow>
            <FButton style={btn} onClick={() => set("scale", nextScale[0])}>
              {t("Розмір: {s}", { s: t(curScale) })}
            </FButton>
          </PanelSectionRow>
        </>
      )}
    </>
  );
}

/** Лише під час гри й лише поточна сесія (LatestClient.txt). */
function NowCard() {
  const [c, setC] = useState<Client | null>(nowCache);
  const visible = useQuickAccessVisible();
  useEffect(() => {
    if (!visible) return;
    const tick = () =>
      clientState()
        .then((r) => {
          if (r.ok) {
            nowCache = r;
            setC(r);
          }
        })
        .catch(() => undefined);
    tick();
    const timer = window.setInterval(tick, 5000);
    return () => window.clearInterval(timer);
  }, [visible]);
  if (!c || !c.found || !c.running) return null;
  const xp = xpHint(c.level, c.area_level, c.town);
  return (
    <>
      <PanelSectionRow>
        <H top={10}>{t("Зараз у грі")}</H>
      </PanelSectionRow>
      <PanelSectionRow>
        <Card>
          <div style={{ fontFamily: SERIF, fontWeight: 700, color: GOLD }}>
            {c.char ? `${c.char}${c.cls ? ` (${c.cls})` : ""}${c.level ? t(", рівень {l}", { l: c.level }) : ""}` : t("Персонаж ще невідомий (з'явиться після першого рівня в цій сесії)")}
          </div>
          {c.zone && (
            <div>
              {c.zone}
              {c.area_level && !c.town ? t(" · рівень зони {l}", { l: c.area_level }) : ""}
            </div>
          )}
          {xp && <div style={{ color: xp.ok ? GOOD : WARN, marginTop: 4 }}>{xp.text}</div>}
          {c.stage && (
            <div style={{ marginTop: 4 }}>
              {t("Етап білда для твого рівня:")} <b>{c.stage.name}</b>
            </div>
          )}
          {(c.deaths ?? 0) > 0 && <div style={{ ...muted, marginTop: 4 }}>{t("Смертей за сесію: {n}", { n: c.deaths })}</div>}
        </Card>
      </PanelSectionRow>
      {c.guide && (
        <PanelSectionRow>
          <Card>
            <div style={{ color: GOLD, fontWeight: 700 }}>{t("Акт {a} · {z}", { a: c.guide.act, z: c.zone })}</div>
            {c.guide.tips.map((tip, i) => (
              <div key={i} style={{ marginTop: 2 }}>
                • {tip}
              </div>
            ))}
            {c.guide.rewards.length > 0 && (
              <div style={{ marginTop: 4, color: GOOD }}>{t("Нагорода: {r}", { r: c.guide.rewards.join(" · ") })}</div>
            )}
          </Card>
        </PanelSectionRow>
      )}
      {c.maps && c.maps.maps > 0 && (
        <PanelSectionRow>
          <Card>
            <div style={{ color: GOLD, fontWeight: 700 }}>{t("Мапи за сесію: {n}", { n: c.maps.maps })}</div>
            <div>
              {c.maps.avg_s ? t("Середній час {n} хв", { n: Math.round(c.maps.avg_s / 60) }) : ""}
              {c.maps.per_hour ? t(" · {n} мап/год", { n: c.maps.per_hour }) : ""}
              {c.maps.deaths ? t(" · смертей {n}", { n: c.maps.deaths }) : ""}
            </div>
            {c.maps.checked_n > 0 && (
              <div style={{ color: GOOD }}>
                {t("Перевірено L4 під час мап: {n} шт., ~{ex} ex", { n: c.maps.checked_n, ex: c.maps.checked_ex })}
              </div>
            )}
            {c.maps.last.map((m, i) => (
              <div key={i} style={{ ...muted, marginTop: 2 }}>
                {m.name} ({m.level}) · {m.open ? t("триває") : m.dur ? t("{n} хв", { n: Math.round(m.dur / 60) }) : "—"}
                {m.deaths ? ` · ☠ ${m.deaths}` : ""}
              </div>
            ))}
          </Card>
        </PanelSectionRow>
      )}
      {c.tracker && <TrackerCard t={c.tracker} levelGuess={c.level_guess} />}
    </>
  );
}

/** Трекер білда: що потрібно саме зараз і що відкриється найближчими рівнями. */
function TrackerCard({ t: tk, levelGuess }: { t: Tracker; levelGuess?: boolean }) {
  const gem = (g: Gem) => (
    <div key={g.name + g.from + g.to} style={{ marginTop: 3 }}>
      <b>{g.name}</b>
      {g.supports.length > 0 && <span style={muted}> + {g.supports.join(", ")}</span>}
    </div>
  );
  return (
    <>
      <PanelSectionRow>
        <H top={10}>{t("Трекер білда · рівень {l}", { l: tk.level })}{levelGuess ? t(" (останній відомий)") : ""}</H>
      </PanelSectionRow>
      <PanelSectionRow>
        <Card>
          <div style={muted}>
            {t("За білдом «{b}»", { b: tk.build })}{tk.approx ? t(" · без розкладу за рівнями (повний білд)") : ""}
          </div>
          {tk.approx && (tk.all ?? []).length > 0 && (
            <>
              <div style={{ color: GOLD, marginTop: 6, fontWeight: 700 }}>{t("Геми білда")}</div>
              {(tk.all ?? []).map((g, i) => (
                <div key={i} style={{ marginTop: 3 }}>
                  <b>{g.name}</b>
                  {g.supports.length > 0 && <span style={muted}> + {g.supports.join(", ")}</span>}
                </div>
              ))}
            </>
          )}
          {tk.now.length > 0 && (
            <>
              <div style={{ color: GOLD, marginTop: 6, fontWeight: 700 }}>{t("Геми зараз")}</div>
              {tk.now.slice(0, 14).map(gem)}
            </>
          )}
          {tk.soon.length > 0 && (
            <>
              <div style={{ color: GOLD, marginTop: 8, fontWeight: 700 }}>{t("Скоро")}</div>
              {tk.soon.map((g, i) => (
                <div key={i} style={{ marginTop: 3 }}>
                  <span style={{ color: WARN }}>{t("з {n} рів.:", { n: g.from })}</span> <b>{g.name}</b>
                  {g.supports.length > 0 && <span style={muted}> + {g.supports.join(", ")}</span>}
                </div>
              ))}
            </>
          )}
          {tk.gear.length > 0 && (
            <>
              <div style={{ color: GOLD, marginTop: 8, fontWeight: 700 }}>{t("Спорядження")}</div>
              {tk.gear.map((g, i) => (
                <div key={i} style={{ marginTop: 2 }}>
                  <span style={muted}>{g.slot}:</span> {g.unique ? <span style={{ color: "#d9853b" }}>{g.unique}</span> : g.hint || "—"}
                </div>
              ))}
            </>
          )}
          {tk.notes.length > 0 && (
            <>
              <div style={{ color: GOLD, marginTop: 8, fontWeight: 700 }}>{t("Поради до пасивок")}</div>
              {tk.notes.map((n, i) => (
                <div key={i} style={{ ...muted, marginTop: 2 }}>
                  {n}
                </div>
              ))}
            </>
          )}
        </Card>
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
  const inDiv = /divine/i.test(p?.primary || "");
  const div = inDiv ? (p?.rates?.exalted ? Math.round(p.rates.exalted) : null) : p?.rates?.divine ? Math.round(1 / p.rates.divine) : null;
  return (
    <>
      <PanelSectionRow>
        <FButton style={btn} onClick={load}>
          {busy ? t("Оновлюю…") : t("Оновити ціни")}
        </FButton>
      </PanelSectionRow>
      {error && (
        <PanelSectionRow>
          <div style={muted}>{t("Немає даних: {e}", { e: error })}</div>
        </PanelSectionRow>
      )}
      {!p && !error && (
        <PanelSectionRow>
          <div style={muted}>{t("Завантажую з poe.ninja…")}</div>
        </PanelSectionRow>
      )}
      {p && (
        <>
          <PanelSectionRow>
            <Card>
              <div style={{ fontFamily: SERIF, fontWeight: 700, color: GOLD }}>{p.league}</div>
              {div && <div>1 Divine ≈ {div} Exalted</div>}
              <div style={muted}>
                {t("Ціни в {c}, джерело poe.ninja", { c: p.primary })}
                {p.t ? t(" · оновлено {time}", { time: new Date(p.t * 1000).toLocaleTimeString(LANG === "uk" ? "uk-UA" : "en-GB", { hour: "2-digit", minute: "2-digit" }) }) : ""}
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

// ------------------------------------------------------------------ вкладка «Предмети»

type ItemRes = { verdict: "good" | "ok" | "no" | "gem" | "unknown"; title: string; lines: string[]; slot?: string; build?: string; t?: number; kind?: string };
const MAP_VERDICT: Record<string, string> = { good: "✅ Безпечна мапа", ok: "🟡 Обережно", no: "⛔ Небезпечна мапа" };
const verdictOf = (r: ItemRes) => {
  const v = r.kind === "waystone" ? MAP_VERDICT[r.verdict] : VERDICT[r.verdict];
  return v ? t(v) : r.verdict;
};
type PriceRes = { ok: boolean; title?: string; text: string; detail?: string; url?: string; total?: number; source?: string; wait?: number };
type ItemSt = { league?: string; enabled?: boolean; l4?: boolean; last?: ItemRes | null; last_price?: PriceRes | null; price?: boolean; watching?: boolean; seen_items?: number };
const setPriceCheck = callable<[boolean], Res<{ price: boolean }>>("set_price_check");
const itemSettings = callable<[], Res<ItemSt>>("item_settings");
const setItemCompare = callable<[boolean], Res<{ enabled: boolean }>>("set_item_compare");
const l4Backup = callable<[unknown], Res<{ backup: any }>>("l4_backup");
const l4GetBackup = callable<[], Res<{ backup: any }>>("l4_backup");
const l4SetState = callable<[boolean], Res<{}>>("l4_set_state");

const VERDICT: Record<string, string> = { good: "✅ Варто взяти", ok: "🟡 Можливо", no: "❌ Не для білда", gem: "💎 Гем з білда", unknown: "❔ Не впізнав" };

// ---- прив'язка L4 → Ctrl+C через редактор розкладок Steam (той самий, що в «Налаштування контролера»)
const POE2 = 2694490, SRC_SW = 5, IN_L4 = 55, IN_R4 = 56, T_KEY = 1, K_LCTRL = 103, K_C = 6;
const K_PAUSE = 72; // Steam keyboard_key = HID usage: 72 = Pause/Break (у X — keysym Pause); PoE2 її не використовує
const CCS = () => (window as any).controllerConfiguratorStore;

async function openBtn(input: number, missing: string) {
  const s = CCS();
  if (!s) throw new Error(t("редактор розкладок Steam недоступний (оновлення Steam?)"));
  if (s.BIsPreviewing || s.m_locationPathname)
    throw new Error(t("Закрий налаштування контролера Steam і спробуй ще раз"));
  const c = (s.m_controllerList || []).find((x: any) => x.eControllerType === 102) ?? (s.m_controllerList || [])[0];
  if (!c) throw new Error(t("вбудований контролер не знайдено"));
  s.EnsureEditingConfiguration(POE2, c.nControllerIndex);
  await s.m_updatingEditingConfigurationPromise;
  const cfg = s.EditingConfiguration;
  if (s.EditingConfigurationAppId !== POE2 || !cfg) throw new Error(t("Steam не відкрив розкладку PoE2"));
  const set = cfg.sets?.[0];
  const group = set?.source_bindings?.find((b: any) => b.key === SRC_SW)?.active_group;
  const inp = group?.inputs?.find((i: any) => i.key === input);
  if (!set || !group || group.mode !== 16 || !inp) throw new Error(missing);
  return { idx: c.nControllerIndex, cfg, set, group, inp };
}
const openL4 = () => openBtn(IN_L4, t("L4 не знайдено в розкладці PoE2"));
const openR4 = () => openBtn(IN_R4, t("R4 не знайдено в розкладці PoE2"));

const setL4 = (ctx: any, i: number, nb?: any) => setBtn(ctx, IN_L4, i, nb);
const setR4 = (ctx: any, i: number, nb?: any) => setBtn(ctx, IN_R4, i, nb);

async function setBtn(ctx: any, input: number, bindingIndex: number, nb?: any) {
  const s = CCS();
  const m: any = {
    action_set_key: ctx.set.key, source_binding_key: SRC_SW, input_key: input, activator_index: 0,
    binding_index: bindingIndex, modeid: ctx.group.modeid, mode_shift: !!ctx.group.mode_shift, source_mode: ctx.group.mode,
  };
  if (nb) m.new_binding = nb;
  s.SetControllerInputBinding(POE2, m);
  await s.m_updatingEditingConfigurationPromise;
  s.SaveEditingConfiguration(POE2);
  await s.m_updatingEditingConfigurationPromise;
}

const keysOf = (inp: any) => (inp?.activators?.[0]?.bindings ?? []).map((b: any) => b?.keyboard_key?.key ?? (b?.type === T_KEY ? -1 : `t${b?.type}`));
const isOurs = (inp: any) => inp?.activators?.length === 1 && JSON.stringify(keysOf(inp)) === JSON.stringify([K_LCTRL, K_C]);

const r4Backup = callable<[unknown], Res<{ backup: any }>>("r4_backup");
const r4GetBackup = callable<[], Res<{ backup: any }>>("r4_backup");
const r4SetState = callable<[boolean], Res<{}>>("r4_set_state");
const isR4Ours = (inp: any) => inp?.activators?.length === 1 && JSON.stringify(keysOf(inp)) === JSON.stringify([K_PAUSE]);

async function bindR4(): Promise<string> {
  const prev = { app: CCS()?.m_appId ?? null, idx: CCS()?.m_unControllerIndex ?? null };
  try {
    return await bindR4Inner();
  } finally {
    restoreEditor(prev);
  }
}

async function unbindR4(): Promise<string> {
  const prev = { app: CCS()?.m_appId ?? null, idx: CCS()?.m_unControllerIndex ?? null };
  try {
    return await unbindR4Inner();
  } finally {
    restoreEditor(prev);
  }
}

async function bindR4Inner(): Promise<string> {
  let ctx = await openR4();
  if (isR4Ours(ctx.inp)) {
    await r4SetState(true);
    return "already";
  }
  const acts = ctx.inp.activators ?? [];
  if (acts.length === 0) throw new Error(t("R4 у розкладці PoE2 порожній — прив'яжи вручну: R4 → Pause"));
  if (ctx.cfg.sets.length !== 1 || acts.length !== 1 || acts[0].activation !== 1 || (acts[0].bindings ?? []).length !== 1)
    throw new Error(t("R4 у твоїй розкладці PoE2 налаштовано по-особливому — не чіпаю. Прив'яжи вручну: R4 → Pause"));
  const bk = await r4Backup({ activators: acts, url: ctx.cfg.url ?? "" });
  if (!bk.ok || !bk.backup) throw new Error(t("Не вдалося зберегти резервну копію R4 — нічого не змінював"));
  await setR4(ctx, 0, { type: T_KEY, keyboard_key: { key: K_PAUSE } }); // замість A (gamepad_button 3)
  ctx = await openR4();
  if (!isR4Ours(ctx.inp)) throw new Error(t("Steam не зберіг прив'язку — спробуй ще раз або вручну"));
  await r4SetState(true);
  return "done";
}

async function unbindR4Inner(): Promise<string> {
  const ctx = await openR4();
  if (!isR4Ours(ctx.inp)) {
    await r4SetState(false);
    return "changed";
  }
  const b = await r4GetBackup();
  const orig = b.ok ? b.backup?.activators?.[0]?.bindings?.[0] : null;
  await setR4(ctx, 0, orig ?? undefined); // повернути A; без копії — прибрати Pause
  await r4SetState(false);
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

async function bindL4(): Promise<string> {
  const prev = { app: CCS()?.m_appId ?? null, idx: CCS()?.m_unControllerIndex ?? null };
  try {
    return await bindL4Inner();
  } finally {
    restoreEditor(prev);
  }
}

async function unbindL4(): Promise<string> {
  const prev = { app: CCS()?.m_appId ?? null, idx: CCS()?.m_unControllerIndex ?? null };
  try {
    return await unbindL4Inner();
  } finally {
    restoreEditor(prev);
  }
}

async function bindL4Inner(): Promise<string> {
  let ctx = await openL4();
  if (isOurs(ctx.inp)) {
    await l4SetState(true);
    return "already";
  }
  const acts = ctx.inp.activators ?? [];
  if (acts.length === 0) throw new Error(t("L4 у розкладці PoE2 порожній — прив'яжи вручну: L4 → Left Control + C"));
  if (ctx.cfg.sets.length !== 1 || acts.length !== 1 || acts[0].activation !== 1 || (acts[0].bindings ?? []).length !== 1)
    throw new Error(t("L4 у твоїй розкладці PoE2 налаштовано по-особливому — не чіпаю. Прив'яжи вручну: L4 → Left Control + C"));
  const bk = await l4Backup({ activators: acts, url: ctx.cfg.url ?? "" });
  if (!bk.ok || !bk.backup) throw new Error(t("Не вдалося зберегти резервну копію L4 — нічого не змінював"));
  await setL4(ctx, 0, { type: T_KEY, keyboard_key: { key: K_LCTRL } });
  ctx = await openL4();
  await setL4(ctx, ctx.inp.activators[0].bindings.length, { type: T_KEY, keyboard_key: { key: K_C } });
  ctx = await openL4();
  if (!isOurs(ctx.inp)) throw new Error(t("Steam не зберіг прив'язку — спробуй ще раз або вручну"));
  await l4SetState(true);
  return "done";
}

async function unbindL4Inner(): Promise<string> {
  const ctx = await openL4();
  if (!isOurs(ctx.inp)) {
    await l4SetState(false);
    return "changed";                         // гравець змінив L4 сам — не чіпаємо
  }
  const b = await l4GetBackup();
  const orig = b.ok ? b.backup?.activators?.[0]?.bindings?.[0] : null;
  await setL4(ctx, 1);                        // прибрати C
  const ctx2 = await openL4();
  if (orig) await setL4(ctx2, 0, orig);       // повернути, що було (зазвичай кнопка X)
  else await setL4(ctx2, 0);                  // копії немає — прибрати й Ctrl, лишити L4 порожнім
  await l4SetState(false);
  return "done";
}

function ItemsTab() {
  const [st, setSt] = useState<ItemSt | null>(null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const visible = useQuickAccessVisible();
  const load = () => itemSettings().then((r) => r.ok && setSt(r)).catch(() => undefined);
  useEffect(() => {
    if (!visible) return;
    load();
    const timer = window.setInterval(load, 4000);
    return () => window.clearInterval(timer);
  }, [visible]);
  const run = async (fn: () => Promise<void>) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      toast("PoE2 Companion", String((e as any)?.message ?? e));
    } finally {
      busyRef.current = false;
      setBusy(false);
      load();
    }
  };
  const last = st?.last;
  return (
    <>
      <PanelSectionRow>
        <Card>
          <div style={{ fontFamily: SERIF, fontWeight: 700, color: GOLD }}>{t("Ціна предметів і вейстоуни")}</div>
          <div style={{ marginTop: 4 }}>
            {t("У грі наведи на предмет і натисни")} <b>L4</b> {t("— унизу екрана в грі з'явиться картка з приблизною ціною (рідкісні — схожі на ринку pathofexile.com, унікальні й валюта — poe.ninja), а для вейстоуна — небезпечні моди під твій білд.")}
          </div>
          <div style={{ ...muted, marginTop: 4 }}>
            {t("L4: {s}", { s: st?.l4 ? t("прив'язано до Ctrl+C ✓") : t("ще не прив'язано") })}
            {st?.watching ? t(" · стежу за буфером") : ""}
          </div>
        </Card>
      </PanelSectionRow>
      <PanelSectionRow>
        <FButton
          style={{ ...btn, ...(st?.l4 ? {} : primary) }}
          onClick={() =>
            run(async () => {
              if (st?.l4) {
                const r = await unbindL4();
                toast(t("L4 повернуто"), r === "changed" ? t("Прив'язку ти змінив сам — її не чіпав") : t("Кнопка знову робить те, що й раніше"));
              } else {
                const r = await bindL4();
                toast(t("L4 прив'язано до Ctrl+C"), r === "already" ? t("Уже було налаштовано") : t("У грі наведи на предмет і натисни L4"));
              }
            })
          }
        >
          {busy ? t("Налаштовую…") : st?.l4 ? t("Прибрати прив'язку L4") : t("Налаштувати L4")}
        </FButton>
      </PanelSectionRow>
      <PanelSectionRow>
        <div style={{ ...muted, marginBottom: 2 }}>{t("Перед видаленням плагіна натисни «Прибрати прив'язку» для L4 і R4 — сам Steam їх не поверне.")}</div>
      </PanelSectionRow>
      <PanelSectionRow>
        <div style={{ ...muted, marginBottom: 2 }}>{t("Ціни — для ліги «{l}» (софткор); для HC і SSF поки не рахуються окремо.", { l: st?.league || "—" })}</div>
      </PanelSectionRow>
      <PanelSectionRow>
        <PToggle label={t("Оцінка на L4")} checked={!!st?.enabled} onChange={(v) => run(async () => { await setItemCompare(v); })} />
      </PanelSectionRow>
      <PanelSectionRow>
        <PToggle
          label={t("Показувати ціну")}
          checked={st?.price ?? true}
          onChange={(v) => run(async () => { await setPriceCheck(v); })}
        />
      </PanelSectionRow>
      {st?.last_price && (
        <>
          <PanelSectionRow>
            <H top={10}>{t("Ціна останнього предмета")}</H>
          </PanelSectionRow>
          <PanelSectionRow>
            <Card>
              <div style={{ fontWeight: 700 }}>
                💰 {st.last_price.title}: {st.last_price.text}
              </div>
              {st.last_price.detail && <div style={muted}>{st.last_price.detail}</div>}
              <div style={{ ...muted, marginTop: 4 }}>
                {st.last_price.source === "poe.ninja" ? t("Джерело: poe.ninja") : t("Джерело: ринок pathofexile.com — ціни виставлених схожих предметів, це орієнтир")}
              </div>
            </Card>
          </PanelSectionRow>
          {st.last_price.url && (
            <PanelSectionRow>
              <FButton style={btn} onClick={() => Navigation.NavigateToExternalWeb(st.last_price!.url!)}>
                {t("Відкрити схожі на ринку")}
              </FButton>
            </PanelSectionRow>
          )}
        </>
      )}
      {last ? (
        <>
          <PanelSectionRow>
            <H top={10}>{t("Останній вейстоун")}</H>
          </PanelSectionRow>
          <PanelSectionRow>
            <Card>
              <div style={{ fontWeight: 700 }}>
                {verdictOf(last)}: {last.title}
              </div>
              {last.lines.map((x, i) => (
                <div key={i} style={{ marginTop: 2 }}>
                  {x}
                </div>
              ))}
              {last.build && <div style={{ ...muted, marginTop: 4 }}>{t("Білд: {b}", { b: last.build })}</div>}
            </Card>
          </PanelSectionRow>
        </>
      ) : !st?.last_price ? (
        <PanelSectionRow>
          <div style={{ ...muted, marginTop: 6 }}>
            {t("Ще жодного предмета. Наведи на предмет у грі й натисни L4.")}
          </div>
        </PanelSectionRow>
      ) : null}
    </>
  );
}

// ------------------------------------------------------------------ панель

const TABS: [string, string][] = [
  ["filter", "Фільтр"],
  ["builds", "Білди"],
  ["items", "Предмети"],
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
      .then((r) => {
        if (!r.ok) {
          setError(r.error);
          return;
        }
        setSt(r);
        setError("");
        if (r.filter.switched && r.filter.switched !== "done")
          toast(t("Фільтр у грі перемкнено"), t("Тепер «{n}» — як на сайті NeverSink", { n: r.filter.switched }));
        else if (r.filter.switched === "done") toast(t("Фільтр у грі перемкнено"), t("Тепер «{n}»", { n: r.filter.name }));
        if (!latestSeen && r.filter.latest) latestSeen = r.filter.latest;
      })
      .catch((e) => setError(String(e)));
  useEffect(() => {
    if (!visible) return;
    reload();
    // свіжий тег NeverSink — окремо, щоб меню не чекало мережу
    refreshLatest()
      .then((r) => {
        if (r.ok && r.tag !== latestSeen) {
          latestSeen = r.tag;
          reload();
        }
      })
      .catch(() => undefined);
  }, [visible]);
  useGamepadScroll(rootRef, !!st, () => {
    const btns = tabsRef.current?.querySelectorAll<HTMLElement>("button, [tabindex]");
    return btns?.[Math.max(0, TABS.findIndex(([id]) => id === lastTab))] ?? null;
  });
  const setTab = (id: string) => {
    lastTab = id;
    setTabState(id);
  };
  return (
    <div
      ref={rootRef}
      style={{ background: "radial-gradient(ellipse at top, rgba(150,22,18,0.22), transparent 55%)", color: BONE }}
    >
      <PanelSection>
        <PanelSectionRow>
          <img
            src={bannerUrl}
            style={{ width: "100%", display: "block", borderRadius: 4, border: "1px solid rgba(150,32,26,0.65)", boxShadow: "0 0 10px rgba(120,16,12,0.45)" }}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <Focusable ref={tabsRef} style={{ display: "flex", gap: 3 }}>
            {TABS.map(([id, label]) => (
              <FButton
                key={id}
                onClick={() => setTab(id)}
                style={{
                  ...(tab === id ? primary : dark),
                  flex: `${t(label).length + 3} 1 0`,      // довші назви («Предмети») — ширша вкладка
                  minWidth: 0,
                  padding: "6px 0",
                  fontSize: 11.5,
                  letterSpacing: 0,
                  fontFamily: SERIF,
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "clip",
                }}
              >
                {t(label)}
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
            <div style={muted}>{t("Шукаю PoE2…")}</div>
          </PanelSectionRow>
        )}
        {st && !st.install && (
          <PanelSectionRow>
            <div style={muted}>{t("Path of Exile 2 (Steam) не знайдено.")}</div>
          </PanelSectionRow>
        )}
        {st && tab === "filter" && <FilterTab st={st} reload={reload} />}
        {st && tab === "builds" && <BuildsTab st={st} reload={reload} />}
        {tab === "items" && <ItemsTab />}
        {tab === "prices" && <PricesTab />}
      </PanelSection>
    </div>
  );
}

let stageTimer = 0;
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
let latestSeen = "";
let lastStage = "";

function stageWatch() {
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
      if (n && lastStage && n !== lastStage)
        toast(t("Рівень {l}: новий етап білда", { l: r.level }), t("Дерево пасивок → Build Planner → «{n}»", { n }));
      if (n) lastStage = n;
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

const onItem = (r: ItemRes) =>
  toaster.toast({ title: `${verdictOf(r)}: ${r.title}`, body: r.lines.slice(0, 3).join(" · "), duration: 7000 });
const onTrade = (r: { who: string; item: string; price: string }) =>
  toaster.toast({ title: t("🤝 Покупець: {who}", { who: r.who }), body: `${r.item} · ${r.price}`, duration: 15000 });
const onOvl = (r: { enabled: boolean }) =>
  toaster.toast({ title: "PoE2 Companion", body: r.enabled ? t("Оверлей увімкнено") : t("Оверлей вимкнено"), duration: 2000 });
const onPrice = (r: PriceRes) =>
  toaster.toast({ title: `💰 ${r.title ?? ""}: ${r.text}`, body: r.detail ?? (r.ok ? "" : t("Ціну не визначено")), duration: 7000 });

export default definePlugin(() => {
  callable<[string], Res<{ lang: string }>>("set_lang")(LANG).catch(() => undefined);
  if (!stageTimer) stageTimer = window.setInterval(stageWatch, 15000);
  addEventListener<[ItemRes]>("p2c_item", onItem);
  addEventListener<[PriceRes]>("p2c_price", onPrice);
  addEventListener<[{ enabled: boolean }]>("p2c_ovl", onOvl);
  addEventListener<[{ who: string; item: string; price: string }]>("p2c_trade", onTrade);
  return {
  name: "PoE2 Companion",
  titleView: (
    <div className={staticClasses.Title} style={{ display: "flex", alignItems: "center", paddingTop: 0, minWidth: 0 }}>
      <LogoTitle />
    </div>
  ),
  content: <Content />,
  icon: <LogoP />,
  onDismount() {
    window.clearInterval(watchTimer);
    watchTimer = 0;
    window.clearInterval(stageTimer);
    stageTimer = 0;
    removeEventListener("p2c_item", onItem);
    removeEventListener("p2c_price", onPrice);
    removeEventListener("p2c_ovl", onOvl);
    removeEventListener("p2c_trade", onTrade);
  },
};
});
