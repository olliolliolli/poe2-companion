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
          ? { outline: "2px solid #f0c27a", outlineOffset: "-2px", boxShadow: "0 0 14px rgba(224,54,44,0.95)", transform: style?.width === "100%" ? "scale(1.02)" : "scale(1.05)" }
          : {}),
      }}
    />
  );
}
