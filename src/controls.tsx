import { Focusable, ModalRoot, showModal } from "@decky/ui";
import { useState } from "react";
import { FButton } from "./fbutton";
import { BONE, GOLD, RED_HI, SERIF, btn, card, primary } from "./styles";

export type Opt = { data: string; label: string };

/** Вікно вибору у стилі плагіна (стандартний Dropdown Steam не перефарбовується — меню відкривається в іншому вікні). */
export function PickModal({ title, options, value, onPick, closeModal }: { title: string; options: Opt[]; value: string; onPick: (v: string) => void; closeModal?: () => void }) {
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
export function PSelect({ label, value, options, onChange }: { label: string; value: string; options: Opt[]; onChange: (v: string) => void }) {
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
export function PToggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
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

export function InfoRow({ children, style }: { children: any; style?: React.CSSProperties }) {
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

export function Card({ children, style }: { children: any; style?: React.CSSProperties }) {
  return <div style={{ ...card, ...style }}>{children}</div>;
}

/** Заголовок розділу: золото з червоним орнаментом під ним. */
export function H({ children, top = 10 }: { children: any; top?: number }) {
  return (
    <div style={{ marginTop: top, width: "100%" }}>
      <div style={{ fontFamily: SERIF, color: GOLD, fontSize: 13, fontWeight: 700, letterSpacing: "1.2px", textTransform: "uppercase", textShadow: "0 1px 3px #000" }}>
        {children}
      </div>
      <div style={{ height: 1, marginTop: 3, background: `linear-gradient(90deg, ${RED_HI}, rgba(179,34,28,0.35) 60%, transparent)` }} />
    </div>
  );
}
