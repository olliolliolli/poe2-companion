// Фокус геймпада й прокрутка після видалення рядка списку (див. keepPlace).

export const rowSel = (attr: string, v: string) => `[${attr}="${v.replace(/["\\]/g, "\\$&")}"]`;

function _scroller(el: HTMLElement | null): HTMLElement | null {
  for (let n = el?.parentElement ?? null; n; n = n.parentElement) {
    const o = getComputedStyle(n).overflowY;
    if ((o === "auto" || o === "scroll") && n.scrollHeight > n.clientHeight) return n;
  }
  return null;
}

/** Перед видаленням рядка: запам'ятати сусіда (наступний у групі, інакше попередній, інакше заголовок групи) і прокрутку.
 *  Повертає функцію, яку викликати після перемальовування: вона повертає прокрутку й ставить туди фокус геймпада.
 *  Без цього Steam, втративши кнопку з фокусом, переносить його на першу кнопку вгорі й прокручує сторінку в самий верх. */
export function keepPlace(rowId: string, group: string, headSel?: string): () => void {
  const rows = [...document.querySelectorAll<HTMLElement>(`[data-p2c-group]`)].filter((r) => r.dataset.p2cGroup === group);
  const i = rows.findIndex((r) => r.dataset.p2cRow === rowId);
  const next = rows[i + 1] ?? rows[i - 1];
  const nextId = next?.dataset.p2cRow;
  const sc = _scroller(rows[i] ?? null);
  const top = sc?.scrollTop ?? 0;
  return () => {
    if (sc) sc.scrollTop = top;
    const target = (nextId && document.querySelector<HTMLElement>(rowSel("data-p2c-row", nextId))) ||
      (headSel ? document.querySelector<HTMLElement>(headSel) : null);
    const btn = target?.querySelector<HTMLElement>(".DialogButton, button");
    try {
      btn?.focus();
    } catch {
      /* фокус не прийняли — лишається хоча б збережена прокрутка */
    }
  };
}
