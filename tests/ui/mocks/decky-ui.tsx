// Заглушка @decky/ui: справжні компоненти живуть у Steam (window.DFL), тут — звичайні елементи DOM.
import { forwardRef } from "react";
import { vi } from "vitest";

const g = globalThis as any;

export const DialogButton = ({ onClick, children, style, preferredFocus }: any) => (
  <button style={style} data-preferred={preferredFocus ? "1" : undefined} onClick={onClick}>
    {children}
  </button>
);
export const Focusable = forwardRef<HTMLDivElement, any>(({ children, style }, ref) => (
  <div ref={ref} style={style}>
    {children}
  </div>
));
export const ModalRoot = ({ children }: any) => <div data-modal="1">{children}</div>;
export const PanelSection = ({ children }: any) => <div>{children}</div>;
export const PanelSectionRow = ({ children }: any) => <div>{children}</div>;
export const TextField = ({ label, value, onChange }: any) => <input aria-label={label} value={value} onChange={onChange} />;
export const showModal = (g.__p2cShowModal ??= vi.fn());
export const Navigation = (g.__p2cNavigation ??= { NavigateToExternalWeb: vi.fn() });
export const staticClasses = { Title: "title" };
export const useQuickAccessVisible = () => true;
