import { DialogButton, DialogButtonProps } from "@decky/ui";
import { useState } from "react";

/** Кнопка плагіна з помітним фокусом геймпада. Типізована як DialogButton: onClick отримує подію кліку,
 *  тож функцію з власними параметрами треба загортати — `onClick={() => install()}`, не `onClick={install}`. */
export function FButton({ style, ...rest }: DialogButtonProps) {
  const [focus, setFocus] = useState(false);
  return (
    <DialogButton
      {...rest}
      noFocusRing
      onGamepadFocus={(e) => { setFocus(true); rest.onGamepadFocus?.(e); }}
      onGamepadBlur={(e) => { setFocus(false); rest.onGamepadBlur?.(e); }}
      style={{
        transition: "transform 0.08s, box-shadow 0.08s",
        ...style,
        ...(focus
          ? { outline: "2px solid #f0c27a", outlineOffset: "-2px", boxShadow: "0 0 14px rgba(224,54,44,0.95)", transform: style?.width === "100%" ? "scale(1.02)" : "scale(1.05)" }
          : {}),
      }}
    />
  );
}
