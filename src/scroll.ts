import { useEffect } from "react";

export const FOCUSABLE = "button, [tabindex]";

function scrollParent(n: HTMLElement | null): HTMLElement | null {
  for (let p = n?.parentElement; p; p = p.parentElement) {
    const oy = getComputedStyle(p).overflowY;
    if ((oy === "auto" || oy === "scroll") && p.scrollHeight > p.clientHeight + 2) return p;
  }
  return null;
}

/** Низ елемента разом із текстом (без кнопок), що йде одразу за ним. */
function blockBottom(target: HTMLElement, root: HTMLElement): number {
  let node: HTMLElement = (target.closest("[data-afps-block]") as HTMLElement) || target;
  let bottom = node.getBoundingClientRect().bottom;
  for (let up = 0; up < 4 && node !== root; up++) {
    let sib = node.nextElementSibling as HTMLElement | null;
    let n = 0;
    while (sib && n < 3 && !sib.matches(FOCUSABLE) && !sib.querySelector(FOCUSABLE)) {
      bottom = Math.max(bottom, sib.getBoundingClientRect().bottom);
      sib = sib.nextElementSibling as HTMLElement | null;
      n++;
    }
    if (n || sib) break;                      // за елементом є сусіди — далі не піднімаємось
    node = node.parentElement as HTMLElement;
    if (!node) break;
  }
  return bottom;
}

export function useGamepadScroll(root: { current: HTMLDivElement | null }, ready: boolean, fallback?: () => HTMLElement | null) {
  useEffect(() => {
    const el = root.current;
    if (!el) return;
    let raf = 0;
    let touch = false;                                      // дотик — не геймпад: прокрутку не чіпаємо
    let lastFocus: HTMLElement | null = null;
    const lastFocusable = () => {
      const all = Array.from(el.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((x) => x.offsetParent !== null);
      return { first: all[0], last: all[all.length - 1] };
    };
    const rel = (x: HTMLElement | undefined, t: HTMLElement) => !!x && (x === t || x.contains(t) || t.contains(x));
    const adjust = (t: HTMLElement, smooth: boolean) => {
      if (!t.isConnected || t.ownerDocument.activeElement !== t || !el.contains(t)) return;
      const sc = scrollParent(t);
      if (!sc) return;
      const behavior: ScrollBehavior = smooth ? "smooth" : "auto";
      const { first, last } = lastFocusable();
      if (rel(last, t)) return sc.scrollTo({ top: sc.scrollHeight, behavior });
      if (rel(first, t)) return sc.scrollTo({ top: 0, behavior });
      const c = sc.getBoundingClientRect();
      const r = t.getBoundingClientRect();
      if (!r.height) return;
      const pad = 14;
      const bottom = Math.min(blockBottom(t, el), r.top + c.height - 2 * pad);   // сам елемент — завжди видно
      let delta = 0;
      if (bottom > c.bottom - pad) delta = bottom - c.bottom + pad;
      else if (r.top < c.top + pad) delta = r.top - c.top - pad;
      if (Math.abs(delta) > 1) sc.scrollTo({ top: sc.scrollTop + delta, behavior });
    };
    const onFocus = (e: FocusEvent) => {
      if (touch) return;
      const t = e.target as HTMLElement;
      lastFocus = t;
      cancelAnimationFrame(raf);
      // одразу після власного scrollIntoView Steam — однією плавною анімацією до потрібної межі
      raf = requestAnimationFrame(() => adjust(t, true));
    };
    const onPointer = () => {
      touch = true;
      window.setTimeout(() => (touch = false), 400);
    };
    // вміст змінив висоту (оновлення статусу) — тримаємо в кадрі те, що у фокусі
    const ro = typeof ResizeObserver !== "undefined"
      ? new ResizeObserver(() => {
          const a = el.ownerDocument.activeElement as HTMLElement | null;
          if (a && el.contains(a) && !touch) adjust(a, false);
        })
      : null;
    ro?.observe(el);
    // елемент у фокусі зник (змінився вміст вкладки) — повертаємо фокус на активну вкладку,
    // інакше Steam лишає його на body і геймпад «не гортає»
    const mo = new MutationObserver(() => {
      const doc = el.ownerDocument;
      if (!lastFocus || lastFocus.isConnected || !doc.hasFocus()) return;
      const a = doc.activeElement as HTMLElement | null;
      if (a && a !== doc.body && a.isConnected) {
        lastFocus = el.contains(a) ? a : null;      // Steam сам перевів фокус — запам'ятовуємо новий
        return;
      }
      lastFocus = null;
      const to = fallback?.() ?? Array.from(el.querySelectorAll<HTMLElement>(FOCUSABLE)).find((x) => x.offsetParent !== null);
      to?.focus();
    });
    mo.observe(el, { childList: true, subtree: true });
    el.addEventListener("focusin", onFocus);
    el.addEventListener("pointerdown", onPointer, true);
    return () => {
      el.removeEventListener("focusin", onFocus);
      el.removeEventListener("pointerdown", onPointer, true);
      ro?.disconnect();
      mo.disconnect();
      cancelAnimationFrame(raf);
    };
  }, [ready]);
}

