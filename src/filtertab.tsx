import { Navigation, PanelSectionRow } from "@decky/ui";
import { useEffect, useMemo, useRef, useState } from "react";
import { activateFilter, cache, checkUpdate, clientState, err, filterOptions, installFilter, toast } from "./backend";
import { Card, PSelect } from "./controls";
import { FButton } from "./fbutton";
import { t } from "./i18n";
import { STRICT_UA, noExt, nsName } from "./logic";
import { GOLD, GOOD, SERIF, WARN, btn, muted, primary } from "./styles";
import type { FilterHint, PlugUpd, Status } from "./types";
import { hintSkipped, skipHint } from "./watch";

// Вкладка «Фільтр».
/** Перевірка оновлень: найсвіжіший реліз на GitHub; якщо новіший — стандартне вікно встановлення Decky. */
export function UpdateButton() {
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
// Вибір строгості / стилю живе поза компонентом (з підпискою): випадний список Steam відкривається
// в окремому вікні, Decky ховає й заново монтує вміст меню — локальний стан скидався б на «Звичайний»
export const filterChoice = { strict: "", style: "" };
export const choiceSubs = new Set<() => void>();
export const setChoice = (p: Partial<typeof filterChoice>) => {
  Object.assign(filterChoice, p);
  choiceSubs.forEach((f) => f());
};
export function useChoice() {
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
export function FilterTab({ st, reload }: { st: Status; reload: () => void }) {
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
  const [hint, setHint] = useState<FilterHint | null>(okHint(cache.now?.filter_hint));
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
