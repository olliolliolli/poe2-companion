// Вкладка «Фільтр»: кнопки передають у бекенд рядки, а не подію кліку (баг 1.9.0), вибір строгості
// переживає перемонтування меню, картка рекомендації і «Не зараз».
import { act, type ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Status } from "../../src/types";
import { backendFn } from "./mocks/decky-api";
import { showModal } from "./mocks/decky-ui";
import { button, click, flush, render } from "./render";

let FilterTab: typeof import("../../src/filtertab").FilterTab;

const status = (filter: Partial<Status["filter"]> = {}): Status => ({
  install: "/games/poe2", compat: "", docs: "/docs/My Games/Path of Exile 2", client: "",
  filter: { installed: false, latest: "v9", ...filter }, builds: [],
});
const HINT = { target: "3-STRICT", current: "1-REGULAR", style: "DEFAULT", why: "Ти на мапах" };

beforeEach(async () => {
  vi.resetModules();                     // свіжий filterChoice і cache для кожного тесту
  ({ FilterTab } = await import("../../src/filtertab"));
  backendFn("filter_options").mockResolvedValue({ ok: true, strictness: ["0-SOFT", "1-REGULAR", "3-STRICT"], styles: ["DEFAULT", "DARKMODE"], name: "" });
  backendFn("client_state").mockResolvedValue({ ok: true, found: true, filter_hint: null });
  backendFn("install_filter").mockResolvedValue({ ok: true, tag: "v9", first: true, name: "", switch: "" });
});

async function mount(st = status()) {
  const reload = vi.fn();
  const r = render(<FilterTab st={st} reload={reload} />);
  await flush();
  return { ...r, reload };
}

/** Вибрати значення у PSelect так, як це робить PickModal. */
function pick(label: string, value: string) {
  click(button(document.body, label));
  const modal = showModal.mock.calls.at(-1)![0] as ReactElement<any>;
  act(() => modal.props.onPick(value));
}

describe("FilterTab", () => {
  it("«Встановити фільтр» передає строгість і стиль рядками, а не подію кліку", async () => {
    const { container, reload } = await mount();
    click(button(container, "Встановити фільтр"));
    await flush();
    const install = backendFn("install_filter");
    expect(install).toHaveBeenCalledTimes(1);
    expect(install).toHaveBeenCalledWith("1-REGULAR", "DEFAULT");
    expect(install.mock.calls[0].every((a: unknown) => typeof a === "string")).toBe(true);
    expect(reload).toHaveBeenCalled();
  });

  it("вибрана строгість переживає перемонтування меню й іде в установку", async () => {
    const first = await mount();
    pick("Строгість", "3-STRICT");
    pick("Стиль", "DARKMODE");
    expect(first.container.textContent).toContain("3 · Строгий");
    first.unmount();

    const again = await mount();
    expect(again.container.textContent).toContain("3 · Строгий");
    expect(again.container.textContent).toContain("Darkmode");
    click(button(again.container, "Встановити фільтр"));
    await flush();
    expect(backendFn("install_filter")).toHaveBeenCalledWith("3-STRICT", "DARKMODE");
  });

  it("встановлений фільтр з іншою строгістю — кнопка «Встановити вибраний»", async () => {
    const { container } = await mount(status({ installed: true, name: "NS", tag: "v9", strictness: "1-REGULAR", style: "DEFAULT" }));
    expect(button(container, "Перевстановити")).toBeTruthy();
    pick("Строгість", "3-STRICT");
    expect(button(container, "Встановити вибраний")).toBeTruthy();
  });

  it("без тек гри — підказка замість установки", async () => {
    const { container } = await mount({ ...status(), docs: "" });
    click(button(container, "Встановити фільтр"));
    await flush();
    expect(backendFn("install_filter")).not.toHaveBeenCalled();
  });

  it("рекомендація: кнопка ставить рекомендовану строгість, «Не зараз» ховає її назавжди", async () => {
    backendFn("client_state").mockResolvedValue({ ok: true, found: true, filter_hint: HINT });
    const first = await mount();
    expect(first.container.textContent).toContain("Час підняти строгість фільтра");
    click(button(first.container, "Встановити 3 · Строгий"));
    await flush();
    expect(backendFn("install_filter")).toHaveBeenCalledWith("3-STRICT", "DEFAULT");

    click(button(first.container, "Не зараз"));
    expect(first.container.textContent).not.toContain("Час підняти строгість фільтра");
    expect(JSON.parse(localStorage.getItem("p2c_fhint_skip")!)).toEqual(["3-STRICT"]);
    first.unmount();

    const again = await mount();
    expect(again.container.textContent).not.toContain("Час підняти строгість фільтра");
  });
});
