import { describe, expect, it } from "vitest";
import { keepPlace, rowSel } from "../../src/focus";

function row(id: string, group: string) {
  const d = document.createElement("div");
  d.dataset.p2cRow = id;
  d.dataset.p2cGroup = group;
  const b = document.createElement("button");
  b.className = "DialogButton";
  b.textContent = id;
  d.appendChild(b);
  return d;
}

describe("keepPlace", () => {
  it("після видалення фокус іде на наступний рядок групи", () => {
    document.body.innerHTML = "";
    const rows = ["a.build", "b.build", "c.build"].map((id) => row(id, "Duelist"));
    rows.forEach((r) => document.body.appendChild(r));
    const restore = keepPlace("b.build", "Duelist");
    rows[1].remove();
    restore();
    expect((document.activeElement as HTMLElement).textContent).toBe("c.build");
  });

  it("останній рядок — фокус на попередній, а без сусідів — на заголовок групи", () => {
    document.body.innerHTML = "";
    const head = document.createElement("div");
    head.dataset.p2cHead = "Witch";
    const hb = document.createElement("button");
    hb.className = "DialogButton";
    hb.textContent = "head";
    head.appendChild(hb);
    document.body.appendChild(head);
    const a = row("x.build", "Witch");
    const b = row("y.build", "Witch");
    document.body.append(a, b);
    let restore = keepPlace("y.build", "Witch", rowSel("data-p2c-head", "Witch"));
    b.remove();
    restore();
    expect((document.activeElement as HTMLElement).textContent).toBe("x.build");
    restore = keepPlace("x.build", "Witch", rowSel("data-p2c-head", "Witch"));
    a.remove();
    restore();
    expect((document.activeElement as HTMLElement).textContent).toBe("head");
  });
});
