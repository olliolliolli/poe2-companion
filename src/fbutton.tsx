import { DialogButton } from "@decky/ui";
import { useState } from "react";

export function FButton({ style, ...rest }: any) {
  const [focus, setFocus] = useState(false);
  return (
    <DialogButton
      {...rest}
      noFocusRing
      onGamepadFocus={() => setFocus(true)}
      onGamepadBlur={() => setFocus(false)}
      style={{
        transition: "transform 0.08s, box-shadow 0.08s",
        ...style,
        ...(focus
          ? { outline: "2px solid #ffffff", outlineOffset: "-2px", boxShadow: "0 0 12px rgba(26,159,255,0.9)", transform: style?.width === "100%" ? "scale(1.02)" : "scale(1.05)" }
          : {}),
      }}
    />
  );
}
