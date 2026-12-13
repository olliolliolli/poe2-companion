// Спільне для всіх тестів інтерфейсу: мова Steam — українська (ключі t() — український текст),
// чистий localStorage і заглушки перед кожним тестом.
import { afterEach, beforeEach, vi } from "vitest";
import { resetBackend, toaster } from "./mocks/decky-api";
import { Navigation, showModal } from "./mocks/decky-ui";

(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
(window as any).LocalizationManager = { m_rgLocalesToUse: ["uk"] };

beforeEach(() => {
  localStorage.clear();
  resetBackend();
  toaster.toast.mockReset();
  showModal.mockReset();
  Navigation.NavigateToExternalWeb.mockReset();
});

afterEach(() => {
  document.body.innerHTML = "";
  vi.useRealTimers();
});
