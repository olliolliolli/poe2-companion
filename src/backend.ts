import { callable, toaster } from "@decky/api";
import type { Bundle, BuildSum, Client, DlItem, ItemSt, OvlSt, Plan, PlugUpd, Prices, Res, Status } from "./types";

// Виклики бекенда (main.py) і спільний кеш. Окремо від index.tsx, щоб модулі інтерфейсу й тести брали їх звідси.

/** Останній стан гри: NowCard пише, FilterTab читає підказку фільтра при монтуванні. */
export const cache: { now: Client | null } = { now: null };

export const toast = (title: string, body = "") => toaster.toast({ title, body });
export const err = (r: { ok: false; error: string }) => toast("PoE2 Companion", r.error);

export const getStatus = callable<[], Res<Status>>("status");
export const refreshLatest = callable<[], Res<{ tag: string }>>("refresh_latest");
export const filterOptions = callable<[], Res<{ strictness: string[]; styles: string[]; name: string }>>("filter_options");
export const activateFilter = callable<[string], Res<{ selected: string }>>("activate_filter");
export const installFilter = callable<[string, string], Res<{ tag: string; first: boolean; name: string; switch: string }>>("install_filter");
export const importBuild = callable<[string], Res<{ build: BuildSum }>>("import_build");
export const getDownloads = callable<[number], Res<{ files: DlItem[] }>>("downloads");
export const importBundle = callable<[string[]], Res<Bundle>>("import_bundle");
export const markChecked = callable<[string], Res<{}>>("mark_checked");
export const readBuild = callable<[string], Res<{ summary: BuildSum; plan: Plan }>>("read_build");
export const deleteBuild = callable<[string], Res<{}>>("delete_build");
export const deleteDownload = callable<[string], Res<{}>>("delete_download");
export const clientState = callable<[], Res<Client>>("client_state");
export const getPrices = callable<[string], Res<Prices>>("prices");
export const checkUpdate = callable<[], Res<PlugUpd>>("check_update");
export const overlaySettings = callable<[], Res<OvlSt>>("overlay_settings");
export const setOverlay = callable<[string, unknown], Res<OvlSt>>("set_overlay");
export const setPriceCheck = callable<[boolean], Res<{ price: boolean }>>("set_price_check");
export const itemSettings = callable<[], Res<ItemSt>>("item_settings");
export const setItemCompare = callable<[boolean], Res<{ enabled: boolean }>>("set_item_compare");
export const l4Backup = callable<[unknown], Res<{ backup: any }>>("l4_backup");
export const l4GetBackup = callable<[], Res<{ backup: any }>>("l4_backup");
export const l4SetState = callable<[boolean], Res<{}>>("l4_set_state");
export const r4Backup = callable<[unknown], Res<{ backup: any }>>("r4_backup");
export const r4GetBackup = callable<[], Res<{ backup: any }>>("r4_backup");
export const r4SetState = callable<[boolean], Res<{}>>("r4_set_state");
