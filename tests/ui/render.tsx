// Мінімальний рендер без @testing-library: createRoot + act з React 18.
import { act, type ReactElement } from "react";
import { createRoot } from "react-dom/client";

export function render(el: ReactElement) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  act(() => root.render(el));
  return {
    container,
    rerender: (next: ReactElement) => act(() => root.render(next)),
    unmount: () => act(() => root.unmount()),
  };
}

export const buttons = (c: ParentNode) => [...c.querySelectorAll("button")];

export function button(c: ParentNode, text: string | RegExp) {
  const b = buttons(c).find((x) => (typeof text === "string" ? x.textContent?.includes(text) : text.test(x.textContent ?? "")));
  if (!b) throw new Error(`кнопки «${text}» немає; є: ${buttons(c).map((x) => x.textContent).join(" | ")}`);
  return b;
}

export function click(el: Element) {
  act(() => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
  });
}

/** Дочекатися промісів (виклики бекенда) і перемалювання. */
export async function flush() {
  await act(async () => {
    for (let i = 0; i < 5; i++) await Promise.resolve();
    await new Promise((r) => setTimeout(r, 0));
  });
}
