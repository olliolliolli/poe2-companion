// Типи відповідей бекенда (main.py).
export type Res<T> = ({ ok: true } & T) | { ok: false; error: string };
export type BuildSum = { file: string; name: string; class?: string; base?: string; author?: string; t?: number; path?: string; link?: string };
export type FilterSt = { name?: string; installed: boolean; tag?: string; latest?: string | null; update?: boolean; strictness?: string; style?: string;
  game?: { selected: string; loaded: string }; custom?: { name: string; t: number };
  running?: boolean; active?: boolean; custom_active?: boolean; reload_needed?: boolean; switched?: string };
export type Tracked = { link: string; host?: string; name: string; author: string; files: number; days: number; due: boolean; updated: number };
export type Status = { install: string; compat: string; docs: string; client: string; filter: FilterSt; builds: BuildSum[]; tracked?: Tracked[] };
export type Plan = {
  name: string; author: string; link: string; class: string; description: string;
  skills: { name: string; lv: [number, number]; supports: string[]; note: string }[];
  passive_stages: { lv: [number, number]; count: number }[];
  passive_notes: { lv: [number, number]; note: string }[];
  gear: { slot: string; lv: [number, number]; unique: string; note: string }[];
  passives_total: number;
};
export type Gem = { name: string; supports: string[]; from: number; to: number };
export type Tracker = { build: string; level: number; now: Gem[]; soon: Gem[]; gear: { slot: string; unique: string; hint: string }[]; notes: string[];
  approx?: boolean; all?: { name: string; supports: string[] }[] };
export type Guide = { act: number; tips: string[]; rewards: string[] };
export type MapSum = { maps: number; avg_s: number | null; per_hour: number | null; deaths: number; checked_n: number; checked_ex: number;
  last: { name: string; level: number; dur: number | null; deaths: number; open: boolean }[] };
export type FilterHint = { target: string; current: string; style: string; why: string };
export type Client = {
  filter_hint?: FilterHint | null;
  overlay_on?: boolean;
  found: boolean; running?: boolean; town?: boolean; stage?: { name: string; file: string } | null; tracker?: Tracker | null;
  guide?: Guide | null; maps?: MapSum | null; level_guess?: boolean; zone?: string | null; area_level?: number | null; char?: string | null; cls?: string | null;
  level?: number | null; deaths?: number; whispers?: { t: string | null; who: string; msg: string }[];
};
export type Prices = { league: string; primary: string; rates: Record<string, number>; t?: number; lines: { id: string; name: string; value: number; change: number | null }[] };
export type DlItem = { path: string; t: number; kind: "zip" | "build" | "filter"; name: string; builds?: string[]; class?: string };
export type Upd = { link: string; name: string; new: boolean; changed: number; added: number; stale?: string[] };
export type Bundle = { builds: BuildSum[]; filter: string | null; command: string; errors?: string[]; update?: Upd[] };
export type PlugUpd = { current: string; version: string; build: number; url: string; sha256: string; newer: boolean };
export type OvlSt = { enabled: boolean; pos: string; scale: number; running: boolean; perf: boolean; r4: boolean; hidden?: boolean };
export type ItemRes = { verdict: "good" | "ok" | "no" | "gem" | "unknown"; title: string; lines: string[]; slot?: string; build?: string; t?: number; kind?: string };
export type PriceRes = { ok: boolean; title?: string; text: string; detail?: string; url?: string; total?: number; source?: string; wait?: number };
export type ItemSt = { league?: string; enabled?: boolean; l4?: boolean; last?: ItemRes | null; last_price?: PriceRes | null; price?: boolean; watching?: boolean; seen_items?: number };
