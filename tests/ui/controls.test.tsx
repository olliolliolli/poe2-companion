// Наші контроли: PSelect + PickModal (вибір строгості), PToggle, FButton.
import { describe, expect, it, vi } from "vitest";
import { type ReactElement } from "react";
import { PSelect, PickModal, PToggle } from "../../src/controls";
import { FButton } from "../../src/fbutton";
import { showModal } from "./mocks/decky-ui";
import { button, buttons, click, render } from "./render";

const OPTS = [
  { data: "1-REGULAR", label: "1 · Звичайний" },
  { data: "3-STRICT", label: "3 · Строгий" },
];

describe("FButton", () => {
  it("onClick отримує подію кліку — тому функцію з параметрами треба загортати (баг 1.9.0)", () => {
    const onClick = vi.fn();
    const { container } = render(<FButton onClick={onClick}>Go</FButton>);
    click(button(container, "Go"));
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(onClick.mock.calls[0][0]).toHaveProperty("type", "click");
  });
});

describe("PSelect / PickModal", () => {
  it("показує підпис вибраного значення, а для невідомого — саме значення", () => {
    const { container, rerender } = render(<PSelect label="Строгість" value="3-STRICT" options={OPTS} onChange={() => undefined} />);
    expect(container.textContent).toContain("3 · Строгий");
    rerender(<PSelect label="Строгість" value="9-NEW" options={OPTS} onChange={() => undefined} />);
    expect(container.textContent).toContain("9-NEW");
  });

  it("клік відкриває PickModal з тими самими опціями й поточним значенням", () => {
    const onChange = vi.fn();
    const { container } = render(<PSelect label="Строгість" value="1-REGULAR" options={OPTS} onChange={onChange} />);
    click(button(container, "Строгість"));
    expect(showModal).toHaveBeenCalledTimes(1);
    const modal = showModal.mock.calls[0][0] as ReactElement<any>;
    expect(modal.type).toBe(PickModal);
    expect(modal.props).toMatchObject({ title: "Строгість", options: OPTS, value: "1-REGULAR", onPick: onChange });
    expect(onChange).not.toHaveBeenCalled();
  });

  it("вибір у вікні передає рядок data (не подію) і закриває вікно", () => {
    const onPick = vi.fn();
    const closeModal = vi.fn();
    const { container } = render(<PickModal title="Строгість" options={OPTS} value="1-REGULAR" onPick={onPick} closeModal={closeModal} />);
    const [reg, strict] = buttons(container);
    expect(reg.textContent).toContain("✓");
    expect(reg.dataset.preferred).toBe("1");
    expect(strict.textContent).not.toContain("✓");
    click(strict);
    expect(onPick).toHaveBeenCalledWith("3-STRICT");
    expect(closeModal).toHaveBeenCalledTimes(1);
  });
});

describe("PToggle", () => {
  it("передає нове булеве значення, а не подію кліку", () => {
    const onChange = vi.fn();
    const { container, rerender } = render(<PToggle label="Оверлей у грі" checked={false} onChange={onChange} />);
    click(button(container, "Оверлей у грі"));
    expect(onChange).toHaveBeenLastCalledWith(true);
    rerender(<PToggle label="Оверлей у грі" checked={true} onChange={onChange} />);
    click(button(container, "Оверлей у грі"));
    expect(onChange).toHaveBeenLastCalledWith(false);
    expect(onChange.mock.calls.every(([v]) => typeof v === "boolean")).toBe(true);
  });
});
