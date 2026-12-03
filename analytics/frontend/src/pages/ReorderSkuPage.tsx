import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, ChevronLeft, ChevronRight, RotateCcw } from "lucide-react";
import { api } from "../api/client";
import { EChart } from "../components/Chart";
import { Badge, Button, Card, cx, ErrorBox, inputCls, PageHeader, Spinner } from "../components/ui";
import { escapeHtml, fmtNumber } from "../lib/format";
import { useWs } from "./WorkspaceLayout";

/** Single-SKU availability dashboard (/reorder/sku/<code>): the Stock availability page's reorder rule for one SKU, with every
 * setting adjustable, a day-by-day stock projection and the survival check. Settings and what-if values change only this
 * view (kept in this browser); the defaults are the workspace's saved reorder settings. The maths is on the server
 * (backend/app/services/reorder_engine.py), equal to the Stock availability page at the default settings. */

type Settings = Record<string, number | string>;
interface Flags { sku: string; name: string | null; grade: string | null; on_list: boolean; ok: boolean; order_now: boolean; watch: boolean; moq_flag: boolean; never: boolean }
interface Index { as_of: string | null; defaults: Settings; settings: Settings; skus: Flags[] }
interface Order { placed: number; arrives: number; qty: number; value: number; position: number; rop: number; placed_date: string; arrives_date: string; existing?: boolean }
interface Month { month: string; actual: number | null; forecast: number | null; source_month: string | null; source_units: number | null }
interface Survival {
  verdict: string; why?: string | null; avg_sales: number; active_months: number; ideal_limit: number; max_limit: number; moq_months?: number;
  mlt_months?: number; buffer_months?: number; ideal_months?: number; land_months?: number; peak_months?: number; highest_months?: number;
  never_reorders?: boolean; min_sales_ideal?: number | null; min_sales_keep?: number | null; max_moq_ideal?: number; max_moq_keep?: number;
}
interface Run {
  status: string; k: number | null; on_hand: number; position: number; selling: number; on_list: boolean; next3: number[]; last_complete_month: string;
  f_mlt?: number; f_mlt_buf?: number; extra?: number; ideal?: number; rop?: number; order_now?: boolean; watch?: boolean; at_arrival?: number;
  f_cover?: number; needed?: number; suggested?: number; order_qty?: number; order_value?: number; f1_after?: number; cover_at_arrival?: number | null;
  runs_out?: boolean; never_triggers?: boolean; f_moq_months?: number; moq_lasts?: number | null; moq_flag?: boolean; moq_cost?: number;
  dates?: { arrival: string; ideal_window_end: string; cover_end: string; first_month_end: string; moq_check_end: string };
  forecast: { method: string; hist: number; recent: number; year_ago: number; growth: number; avg: number; start: string | null };
  months: Month[];
  projection: { on_hand: number[]; position: number[]; rop: number[]; ideal: number[]; orders: Order[]; stockout_spans: [number, number][];
                lost: number; stockout_days: number; first_stockout: number | null; first_stockout_date: string | null } | null;
  survival: Survival;
}
interface View {
  sku: string; as_of: string; changed: boolean; settings: Settings; defaults: Settings; overrides: Record<string, any>;
  info: { name: string | null; category: string | null; sub_category: string | null; status: string; factory: string | null; can_be_ordered: boolean };
  saved: { grade: string | null; moq: number | null; mlt: number | null; cost: number | null; po: number | null; stock: number };
  current: Run; default: Run | null;
}

const C = { blue: "#2856c4", green: "#14b8a6", red: "#e11d48", amber: "#f59e0b", orange: "#f97316", grey: "#94a3b8", violet: "#7c3aed", slate: "#475569" };

const SETTINGS: { group: string; items: { key: string; label: string; min: number; max: number; step: number; hint?: string; pct?: boolean }[] }[] = [
  { group: "Planning", items: [
    { key: "horizon_months", label: "Projection length (months)", min: 6, max: 36, step: 1 },
    { key: "open_po_days", label: "Today's open PO arrives after (days)", min: 0, max: 180, step: 5, hint: "0 = after the SKU's MLT" },
  ] },
  { group: "Safety stock", items: [
    { key: "buffer_days", label: "Buffer days", min: 0, max: 120, step: 5, hint: "ideal stock = forecast for MLT + buffer days + extra stock" },
    { key: "extra_moq", label: "Extra stock (share of MOQ)", min: 0, max: 2, step: 0.05, pct: true },
  ] },
  { group: "Order trigger: reorder point = ideal − k × MOQ", items: [
    { key: "k_a", label: "k, grade A", min: 0, max: 1.5, step: 0.05, hint: "smaller k = order earlier" },
    { key: "k_b", label: "k, grade B", min: 0, max: 1.5, step: 0.05 },
    { key: "k_c", label: "k, grade C", min: 0, max: 1.5, step: 0.05 },
  ] },
  { group: "Order size", items: [
    { key: "cover_months", label: "Cover after arrival (months)", min: 1, max: 12, step: 1, hint: "order = larger of MOQ and this many months' forecast − stock at arrival" },
  ] },
  { group: "Forecast", items: [
    { key: "growth_min", label: "Growth factor, minimum", min: 0, max: 1, step: 0.05 },
    { key: "growth_max", label: "Growth factor, maximum", min: 1, max: 4, step: 0.1 },
    { key: "growth_lookback", label: "Growth look-back (months)", min: 1, max: 12, step: 1, hint: "last N months ÷ the same N months a year earlier" },
    { key: "hist_months", label: "History for 'last year' method (months)", min: 1, max: 24, step: 1, hint: "less = average since launch" },
  ] },
  { group: "Lists", items: [
    { key: "selling_lookback", label: "'Currently selling' look-back (months)", min: 1, max: 12, step: 1 },
    { key: "moq_months", label: "Flag MOQ lasting more than (months)", min: 1, max: 24, step: 1 },
  ] },
];

const FILTERS: [string, string, (f: Flags) => boolean][] = [
  ["list", "On the reorder list", (f) => f.on_list],
  ["order", "Order now", (f) => f.on_list && f.order_now],
  ["watch", "Watch list", (f) => f.on_list && f.watch],
  ["moq", "MOQ lasts too long", (f) => f.on_list && f.moq_flag],
  ["never", "Never triggers", (f) => f.on_list && f.never],
  ["notok", "Rule can't be applied", (f) => !f.ok],
  ["all", "All SKUs", () => true],
];

const n0 = (v: number | null | undefined) => (v === null || v === undefined ? "–" : fmtNumber(Math.round(v), undefined, false));
const n1 = (v: number | null | undefined) => (v === null || v === undefined ? "–" : v.toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 }));
const n2 = (v: number | null | undefined) => (v === null || v === undefined ? "–" : v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const rs = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `₹${fmtNumber(v)}`);
const yn = (v: boolean | null | undefined) => (v === null || v === undefined ? "–" : v ? "YES" : "NO");
const dt = (iso: string | null | undefined) => (iso ? new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "–");
const mon = (iso: string) => new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", { month: "short", year: "2-digit", timeZone: "UTC" });
const addDays = (iso: string, n: number) => new Date(Date.parse(iso + "T00:00:00Z") + n * 86400000).toISOString().slice(0, 10);
const showSetting = (key: string, v: any, pct?: boolean) => (pct ? `${Math.round(Number(v) * 100)}%` : key === "open_po_days" && Number(v) === 0 ? "= MLT" : String(v));

/** Where a SKU stands on the reorder rule, for the picker's status column. */
function skuStatus(f: Flags): [string, "red" | "amber" | "violet" | "slate" | "green"] {
  if (!f.ok) return ["Rule can't be applied", "slate"];
  if (!f.on_list) return ["Not on list", "slate"];
  if (f.order_now) return ["Order now", "red"];
  if (f.watch) return ["Watch", "amber"];
  if (f.never) return ["Never triggers", "violet"];
  return ["On list", "green"];
}

/** Searchable SKU picker: empty box shows the chosen list; typing searches every SKU by code and name. */
function SkuPicker({ all, list, listLabel, current, onPick }:
  { all: Flags[]; list: Flags[]; listLabel: string; current: string; onPick: (code: string) => void }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [hi, setHi] = useState(0);
  const inList = useMemo(() => new Set(list.map((x) => x.sku)), [list]);
  const matches = useMemo(() => {
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return list;
    const rank = (f: Flags) => {
      const code = f.sku.toLowerCase();
      return code === words[0] ? 0 : code.startsWith(words[0]) ? 1 : code.includes(words[0]) ? 2 : 3;
    };
    return all.filter((f) => { const hay = `${f.sku} ${f.name || ""}`.toLowerCase(); return words.every((w) => hay.includes(w)); })
      .sort((a, b) => rank(a) - rank(b) || a.sku.localeCompare(b.sku));
  }, [q, all, list]);
  const shown = matches.slice(0, 100);
  useEffect(() => setHi(0), [q, open]);
  const choose = (f?: Flags) => { if (!f) return; setOpen(false); setQ(""); onPick(f.sku); };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setHi((h) => Math.min(h + 1, shown.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)); }
    else if (e.key === "Enter") { e.preventDefault(); if (open && shown.length) choose(shown[hi]); else setOpen(true); }
    else if (e.key === "Escape") { setOpen(false); setQ(""); }
  };
  useEffect(() => { document.getElementById(`sku-opt-${hi}`)?.scrollIntoView({ block: "nearest" }); }, [hi]);
  return (
    <div className="relative min-w-[16rem] flex-1 text-xs text-slate-500">
      <span>SKU (type a code or part of the name)</span>
      <input value={q} placeholder={current ? `${current} — type to find another` : "Type a code or name"}
        onChange={(e) => { setQ(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)} onKeyDown={onKey}
        role="combobox" aria-expanded={open} aria-controls="sku-picker-list" className={inputCls} />
      {open && (
        <div id="sku-picker-list" role="listbox" className="absolute left-0 right-0 z-20 mt-1 max-h-80 overflow-auto rounded-md border border-slate-200 bg-white shadow-lg">
          <div className="sticky top-0 border-b border-slate-100 bg-slate-50 px-2.5 py-1 text-[11px] text-slate-500">
            {q.trim() ? `${matches.length} SKU${matches.length === 1 ? "" : "s"} match${matches.length > 100 ? " (first 100 shown)" : ""}` : `${listLabel}: ${list.length} SKUs`}
            <span className="float-right">↑↓ to move, Enter to open</span>
          </div>
          {!shown.length && <div className="px-2.5 py-2 text-sm text-slate-500">No SKU matches “{q}”.</div>}
          {shown.map((f, i) => {
            const [label, tone] = skuStatus(f);
            return (
              <div key={f.sku} id={`sku-opt-${i}`} role="option" aria-selected={i === hi}
                onMouseDown={(e) => { e.preventDefault(); choose(f); }} onMouseEnter={() => setHi(i)}
                className={cx("flex cursor-pointer items-center gap-2 px-2.5 py-1.5 text-sm", i === hi ? "bg-brand-50" : "", f.sku === current && "font-semibold")}>
                <span className="w-28 shrink-0 font-mono text-slate-800">{f.sku}</span>
                <span className="min-w-0 flex-1 truncate text-slate-600">{f.name || "–"}</span>
                {f.grade && <Badge tone="blue">{f.grade}</Badge>}
                <Badge tone={tone}>{label}</Badge>
                {q.trim() && !inList.has(f.sku) && <span className="text-[10px] text-slate-400">not in list</span>}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function load<T>(key: string, fallback: T): T {
  try { const v = localStorage.getItem(key); return v ? (JSON.parse(v) as T) : fallback; } catch { return fallback; }
}
function save(key: string, v: unknown) {
  try { localStorage.setItem(key, JSON.stringify(v)); } catch { /* private window: settings just aren't remembered */ }
}

/** Re-fetch `fn` a moment after `key` stops changing; keeps the last result on screen meanwhile. */
function useLive<T>(key: string, fn: () => Promise<T>, delay = 250) {
  const [data, setData] = useState<T | undefined>();
  const [error, setError] = useState<any>(null);
  const [busy, setBusy] = useState(true);
  useEffect(() => {
    let alive = true;
    setBusy(true);
    const t = setTimeout(() => {
      fn().then((d) => { if (alive) { setData(d); setError(null); } })
        .catch((e) => alive && setError(e))
        .finally(() => alive && setBusy(false));
    }, delay);
    return () => { alive = false; clearTimeout(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return { data, error, busy };
}

export default function ReorderSkuPage() {
  const { ws, base } = useWs();
  const { sku = "" } = useParams();
  const navigate = useNavigate();
  const storeKey = `ellementry.reorderSku.${ws.id}`;
  const [changes, setChanges] = useState<Settings>(() => load(`${storeKey}.settings`, {}));
  const [filter, setFilter] = useState<string>(() => load(`${storeKey}.filter`, "list"));
  const [whatIf, setWhatIf] = useState<Record<string, Record<string, any>>>({});
  useEffect(() => save(`${storeKey}.settings`, changes), [storeKey, changes]);
  useEffect(() => save(`${storeKey}.filter`, filter), [storeKey, filter]);

  const ov = whatIf[sku] || {};
  const idx = useLive(JSON.stringify(["i", ws.id, changes]), () => api.post<Index>(`/workspaces/${ws.id}/reorder/sku-index`, { settings: changes }), 400);
  const view = useLive(JSON.stringify(["v", ws.id, sku, changes, ov]),
    () => api.post<View>(`/workspaces/${ws.id}/reorder/sku-view/${encodeURIComponent(sku)}`, { settings: changes, overrides: ov }), 150);

  const defaults = view.data?.defaults || idx.data?.defaults;
  const current: Settings = useMemo(() => ({ ...(defaults || {}), ...changes }), [defaults, changes]);
  const list = useMemo(() => {
    const f = FILTERS.find((x) => x[0] === filter) || FILTERS[0];
    return (idx.data?.skus || []).filter(f[2]);
  }, [idx.data, filter]);
  const pos = list.findIndex((x) => x.sku === sku);
  const go = (code: string) => code && code !== sku && navigate(`${base}/reorder/sku/${encodeURIComponent(code)}`);
  const step = (dir: number) => {
    if (!list.length) return;
    const i = pos < 0 ? 0 : (pos + dir + list.length) % list.length;
    go(list[i].sku);
  };
  const setSetting = (key: string, v: number | string) => {
    const next = { ...changes };
    if (defaults && String(defaults[key]) === String(v)) delete next[key]; else next[key] = v;
    setChanges(next);
  };
  const setOv = (key: string, v: any) => {
    const next = { ...ov };
    const saved = view.data?.saved as any;
    if (v === "" || v === null || (saved && String(saved[key] ?? "") === String(v))) delete next[key];
    else next[key] = key === "grade" ? v : Number(v);
    setWhatIf({ ...whatIf, [sku]: next });
  };
  const d = view.data;
  return (
    <div>
      <PageHeader title={<span>SKU availability <span className="font-mono text-base text-slate-500">{sku}</span></span>}
        subtitle={<>The reorder rule of the Stock availability page for one SKU, with every setting adjustable. Changes here only change this view; nothing is saved to the workspace.</>}
        actions={<Link to={`${base}/reorder`} className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"><ArrowLeft className="h-4 w-4" /> Stock availability</Link>} />

      <div className="grid gap-4 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <SettingsPanel current={current} defaults={defaults} asOf={d?.as_of || idx.data?.as_of || null}
          onChange={setSetting} onReset={() => { setChanges({}); setWhatIf({}); }} />

        <div className="min-w-0">
          <Card className="mb-3">
            <div className="flex flex-wrap items-end gap-2">
              <SkuPicker all={idx.data?.skus || []} list={list} listLabel={(FILTERS.find((x) => x[0] === filter) || FILTERS[0])[1]}
                current={sku} onPick={go} />
              <label className="text-xs text-slate-500">List
                <select value={filter} onChange={(e) => setFilter(e.target.value)} className="block rounded-md border border-slate-300 px-2 py-1.5 text-sm text-slate-800">
                  {FILTERS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                </select>
              </label>
              <Button onClick={() => step(-1)} disabled={!list.length}><ChevronLeft className="h-4 w-4" /> Prev</Button>
              <Button onClick={() => step(1)} disabled={!list.length}>Next <ChevronRight className="h-4 w-4" /></Button>
              <span className="pb-2 text-xs text-slate-500">{idx.data ? (pos >= 0 ? `${pos + 1} of ${list.length}` : `${list.length} in this list (not this SKU)`) : "…"}</span>
              {(view.busy || idx.busy) && <span className="pb-2 text-xs text-slate-400">updating…</span>}
            </div>
            {d && <WhatIf d={d} ov={ov} onChange={setOv} onReset={() => setWhatIf({ ...whatIf, [sku]: {} })} />}
          </Card>

          {view.error && <ErrorBox error={view.error} />}
          {!d && !view.error && <Spinner label="Working out this SKU…" />}
          {d && <Dashboard d={d} s={current} />}
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------------------------- settings panel

function SettingsPanel({ current, defaults, asOf, onChange, onReset }:
  { current: Settings; defaults?: Settings; asOf: string | null; onChange: (k: string, v: number | string) => void; onReset: () => void }) {
  const differs = (k: string) => defaults !== undefined && String(current[k]) !== String(defaults[k]);
  const anyChanged = defaults !== undefined && Object.keys(defaults).some(differs);
  return (
    <aside className="self-start rounded-lg border border-slate-200 bg-white p-3 shadow-sm lg:sticky lg:top-3 lg:max-h-[calc(100vh-1.5rem)] lg:overflow-y-auto">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold text-slate-900">Settings</h2>
        <Button size="sm" onClick={onReset} disabled={!anyChanged}><RotateCcw className="h-3.5 w-3.5" /> Reset to defaults</Button>
      </div>
      <p className="mt-1 text-[11px] text-slate-500">Every number and chart updates as you move a slider. Defaults are the workspace's saved reorder settings; changes are kept in this browser only.
        {anyChanged && <> The <span className="font-medium text-violet-700">dashed violet line</span> on the charts is the result with the defaults.</>}</p>
      <div className="mt-3 border-t border-slate-100 pt-2">
        <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">As-of date</div>
        <label className={cx("mt-1 block text-sm", differs("as_of") && "text-violet-700")}>
          <input type="date" value={String(current.as_of || asOf || "")} onChange={(e) => e.target.value && onChange("as_of", e.target.value)} className={inputCls} />
          <span className="text-[11px] text-slate-500">The plan is made on this day; the forecast starts the next day.{differs("as_of") && <span className="text-violet-700"> Default {dt(String(defaults!.as_of))}.</span>}</span>
        </label>
      </div>
      {SETTINGS.map((g) => (
        <div key={g.group} className="mt-3 border-t border-slate-100 pt-2">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{g.group}</div>
          {g.items.map((it) => {
            const v = current[it.key];
            const ch = differs(it.key);
            return (
              <label key={it.key} className="mt-2 block">
                <span className="flex justify-between gap-2 text-[13px] text-slate-700">
                  <span className={cx(ch && "text-violet-700")}>{it.label}</span>
                  <b className="tabular-nums">{v === undefined ? "–" : showSetting(it.key, v, it.pct)}</b>
                </span>
                <input type="range" min={it.min} max={it.max} step={it.step} value={Number(v ?? it.min)} aria-label={it.label}
                  onChange={(e) => onChange(it.key, Number(e.target.value))} className="w-full accent-brand-600" />
                <span className="block text-[11px] text-slate-500">
                  {ch && <span className="text-violet-700">default {showSetting(it.key, defaults![it.key], it.pct)}. </span>}{it.hint}
                </span>
              </label>
            );
          })}
        </div>
      ))}
    </aside>
  );
}

// ----------------------------------------------------------------------------------------------- what-if fields

function WhatIf({ d, ov, onChange, onReset }: { d: View; ov: Record<string, any>; onChange: (k: string, v: any) => void; onReset: () => void }) {
  const s = d.saved;
  const num = (key: string, label: string, saved: number | null) => (
    <label className="w-28 text-xs text-slate-500">{label}
      <input type="number" min={0} step={1} value={ov[key] ?? saved ?? ""} onChange={(e) => onChange(key, e.target.value)}
        className={cx(inputCls, key in ov && "border-violet-400 bg-violet-50")} />
      <span className="text-[11px]">saved {saved === null || saved === undefined ? "none" : n0(saved)}</span>
    </label>
  );
  return (
    <div className="mt-3 border-t border-slate-100 pt-3">
      <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-700">
        <b>{d.info.name}</b><span>{d.info.category}</span><span>{d.info.status}</span><span>{d.info.factory || "factory unknown"}</span>
        <span>Cost {rs(s.cost)}</span>
        {!d.info.can_be_ordered && <Badge tone="amber">cannot be ordered</Badge>}
        {d.current.on_list ? <Badge tone="blue">on the reorder list</Badge> : <Badge>not on the reorder list</Badge>}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <span className="pb-6 text-xs text-slate-500">What-if for this SKU:</span>
        <label className="w-24 text-xs text-slate-500">Grade
          <select value={ov.grade ?? s.grade ?? ""} onChange={(e) => onChange("grade", e.target.value)}
            className={cx(inputCls, "grade" in ov && "border-violet-400 bg-violet-50")}>
            <option value="">(none)</option><option>A</option><option>B</option><option>C</option>
          </select>
          <span className="text-[11px]">saved {s.grade || "none"}</span>
        </label>
        {num("moq", "MOQ", s.moq)}
        {num("mlt", "MLT (days)", s.mlt)}
        {num("stock", "Stock on hand", s.stock)}
        {num("po", "Open PO", s.po ?? 0)}
        <Button size="sm" className="mb-5" onClick={onReset} disabled={!Object.keys(ov).length}>Reset SKU</Button>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------------------------- the dashboard

function Was({ now, before, f }: { now: any; before: any; f: (v: any) => string }) {
  if (before === undefined || f(before) === f(now)) return null;
  return <span className="ml-1.5 text-xs font-medium text-violet-700">(default {f(before)})</span>;
}

function Tile({ label, children, note, tone }: { label: string; children: React.ReactNode; note?: React.ReactNode; tone?: "red" | "amber" | "green" }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3 shadow-sm">
      <div className="text-xs text-slate-500">{label}</div>
      <div className={cx("mt-1 text-xl font-semibold tabular-nums", tone === "red" ? "text-red-700" : tone === "amber" ? "text-amber-700" : tone === "green" ? "text-emerald-700" : "text-slate-900")}>{children}</div>
      {note && <div className="mt-0.5 text-[11px] text-slate-500">{note}</div>}
    </div>
  );
}

function Dashboard({ d, s }: { d: View; s: Settings }) {
  const r = d.current, b = d.default || undefined;
  const ok = r.status === "OK";
  const moq = d.overrides.moq ?? d.saved.moq;
  const decision = !ok ? r.status : r.order_now ? "Order now" : r.watch ? "Watch" : "OK";
  const decisionOf = (x?: Run) => (!x ? undefined : x.status !== "OK" ? x.status : x.order_now ? "Order now" : x.watch ? "Watch" : "OK");
  const pr = r.projection;
  return (
    <div className="grid gap-3">
      {!ok && <div className="rounded-md bg-amber-50 p-3 text-sm text-amber-900">The rule can't be applied: {r.status}. Use the what-if fields above to try a grade, MOQ or MLT.</div>}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Tile label="Stock position · reorder point" note={<>on hand {n0(r.on_hand)} + open PO {n0(r.position - r.on_hand)}{ok && <> · ROP = ideal − {r.k} × MOQ {n0(moq)}</>}</>}>
          {n0(r.position)} <span className="text-slate-400">·</span> {ok ? n0(r.rop) : "–"}
          <Was now={r.rop} before={b?.rop} f={n0} />
        </Tile>
        <Tile label="Ideal stock · decision" tone={r.order_now ? "red" : r.watch ? "amber" : ok ? "green" : undefined}
          note={ok ? `forecast for MLT + ${s.buffer_days} days ${n0(r.f_mlt_buf)} + extra ${n0(r.extra)}` : undefined}>
          {ok ? n0(r.ideal) : "–"} <span className="text-slate-400">·</span> {decision}
          <Was now={decision} before={decisionOf(b)} f={String} />
        </Tile>
        <Tile label={r.order_now ? "Order quantity · value" : "Order quantity if ordered · value"}
          note={ok ? `larger of MOQ ${n0(moq)} and needed ${n0(r.needed)}` : undefined}>
          {ok ? n0(r.order_now ? r.order_qty : r.suggested) : "–"} <span className="text-slate-400">·</span> {ok ? rs((r.order_now ? r.order_qty! : r.suggested!) * (d.saved.cost || 0) || null) : "–"}
          <Was now={r.order_now ? r.order_qty : r.suggested} before={b ? (b.order_now ? b.order_qty : b.suggested) : undefined} f={n0} />
        </Tile>
        <Tile label="Runs out before arrival" tone={r.runs_out ? "red" : undefined}
          note={ok ? `forecast during the ${d.overrides.mlt ?? d.saved.mlt}-day MLT ${n0(r.f_mlt)} vs position ${n0(r.position)}` : undefined}>
          {ok ? yn(r.runs_out) : "–"}<Was now={r.runs_out} before={b?.runs_out} f={yn} />
        </Tile>
        <Tile label="One MOQ lasts" tone={r.moq_flag ? "amber" : undefined}
          note={ok ? (r.moq_flag ? `more than ${s.moq_months} months (flagged)` : `within ${s.moq_months} months`) : undefined}>
          {ok ? (r.moq_lasts === null ? "no forecast" : `${n1(r.moq_lasts)} months`) : "–"}
          <Was now={r.moq_lasts} before={b?.moq_lasts} f={(v) => (v === null || v === undefined ? "no forecast" : n1(v))} />
        </Tile>
        <Tile label="First stock-out in the projection" tone={pr?.first_stockout_date ? "red" : ok ? "green" : undefined}
          note={pr ? (pr.stockout_days ? `${pr.stockout_days} days out of stock, ${n0(pr.lost)} units of demand lost` : `none in ${s.horizon_months} months`) : undefined}>
          {pr ? (pr.first_stockout_date ? dt(pr.first_stockout_date) : "None") : "–"}
          <Was now={pr?.first_stockout_date ?? null} before={b ? (b.projection?.first_stockout_date ?? null) : undefined} f={(v) => (v ? dt(v) : "None")} />
        </Tile>
        <SurvivalTile v={r.survival} before={b?.survival} />
        <Tile label="Forecast, next 3 months" note={`${r.forecast.method}; growth factor ${n2(r.forecast.growth)}`}>
          {n0(r.next3.reduce((a, x) => a + (x || 0), 0))}
          <Was now={r.next3.reduce((a, x) => a + (x || 0), 0)} before={b?.next3.reduce((a, x) => a + (x || 0), 0)} f={n0} />
        </Tile>
      </div>

      <SalesChart r={r} b={b} s={s} />
      <ProjectionChart d={d} s={s} />
      <div className="grid gap-3 xl:grid-cols-2">
        <DecisionChart r={r} s={s} mlt={d.overrides.mlt ?? d.saved.mlt} />
        <OrdersTable r={r} />
      </div>
      <StepsTable d={d} s={s} />
    </div>
  );
}

function SurvivalTile({ v, before }: { v: Survival; before?: Survival }) {
  const tone = v.verdict === "Ideal" ? "green" : v.verdict === "Above ideal" ? "amber" : v.verdict === "Remove" ? "red" : undefined;
  return (
    <Tile label="Survival verdict" tone={tone}
      note={v.highest_months !== undefined ? <>
        holds up to <b>{n1(v.highest_months)} months</b> of its own sales ({n1(v.avg_sales)}/month over {v.active_months} months); Ideal ≤ {v.ideal_limit}, keep ≤ {v.max_limit}.
        {" "}Min sales/month for Ideal {v.min_sales_ideal ? n1(v.min_sales_ideal) : "not possible"}, to keep {v.min_sales_keep ? n1(v.min_sales_keep) : "not possible"}.
        {v.why && <> {v.why}.</>}
      </> : v.verdict === "No sales" ? "no net sales in the last 12 months" : "no grade, MOQ or MLT"}>
      {v.verdict}<Was now={v.verdict} before={before?.verdict} f={String} />
    </Tile>
  );
}

const baseChart = { textStyle: { fontFamily: "Inter, Segoe UI, system-ui, sans-serif" }, animation: false };

function SalesChart({ r, b, s }: { r: Run; b?: Run; s: Settings }) {
  const F = r.forecast;
  const option = useMemo(() => {
    const months = r.months;
    const bm = new Map((b?.months || []).map((m) => [m.month, m.forecast]));
    return {
      ...baseChart,
      tooltip: { trigger: "axis", confine: true, formatter: (ps: any[]) => {
        const m = months[ps[0].dataIndex];
        const lines = [`<b>${escapeHtml(mon(m.month))}</b>`];
        if (m.actual !== null) lines.push(`Actual net sales: ${n1(m.actual)}`);
        if (m.forecast !== null) lines.push(`Forecast: ${n1(m.forecast)}`);
        if (m.source_month) lines.push(`copies ${escapeHtml(mon(m.source_month))} (${n1(m.source_units)}) × growth ${n2(F.growth)}`);
        if (bm.get(m.month) !== undefined && bm.get(m.month) !== null) lines.push(`<span style="color:${C.violet}">Forecast, defaults: ${n1(bm.get(m.month))}</span>`);
        return lines.join("<br/>");
      } },
      legend: { top: 0, left: 0, textStyle: { fontSize: 11 } },
      grid: { left: 8, right: 12, top: 34, bottom: 8, containLabel: true },
      xAxis: { type: "category", data: months.map((m) => mon(m.month)), axisLabel: { hideOverlap: true } },
      yAxis: { type: "value", name: "units", nameTextStyle: { fontSize: 11 } },
      series: [
        { name: "Actual net sales", type: "bar", stack: "u", data: months.map((m) => m.actual), itemStyle: { color: C.blue }, barMaxWidth: 18 },
        { name: "Forecast", type: "bar", stack: "u", data: months.map((m) => m.forecast), itemStyle: { color: C.orange }, barMaxWidth: 18 },
        { name: "Month the forecast copies (before growth)", type: "line", data: months.map((m) => m.source_units), lineStyle: { color: C.grey, type: "dashed", width: 1.5 },
          itemStyle: { color: C.grey }, symbolSize: 4, connectNulls: false },
        ...(b ? [{ name: "Forecast with the defaults", type: "line", data: months.map((m) => bm.get(m.month) ?? null), lineStyle: { color: C.violet, type: "dashed", width: 2 },
          itemStyle: { color: C.violet }, symbolSize: 3 }] : []),
      ],
    };
  }, [r, b, F.growth]);
  const why = F.method === "No history" ? "No sales history before the last complete month, so the forecast is 0."
    : F.method.startsWith("New") ? `${F.hist} months of history (fewer than ${s.hist_months}): every month is forecast at the average since launch, ${n1(F.avg)} units a month.`
      : `Same month last year × growth. The last ${s.growth_lookback} complete months sold ${n0(F.recent)}, the same months a year earlier ${n0(F.year_ago)}: ` +
        (F.year_ago <= 0 ? "a year earlier was 0, so growth = 1." : `growth ${n2(F.recent / F.year_ago)}, held between ${s.growth_min} and ${s.growth_max} → ${n2(F.growth)}.`) +
        " A forecast month whose year-earlier month is not complete copies the month a year before that (hover a bar to see which).";
  return (
    <Card title={<span>Sales and forecast <span className="ml-2 font-normal text-slate-500">growth factor <b className="text-slate-800">{n2(F.growth)}</b>{b && b.forecast.growth !== F.growth && <span className="text-violet-700"> (default {n2(b.forecast.growth)})</span>}</span></span>}>
      <div className="h-72"><EChart option={option as any} /></div>
      <p className="mt-1 text-xs text-slate-500">Net units sold (sold − returned) per complete month, then the forecast from {mon(r.months.find((m) => m.forecast !== null)?.month || r.last_complete_month)}. {why} Each month's forecast is spread evenly over its days.</p>
    </Card>
  );
}

function ProjectionChart({ d, s }: { d: View; s: Settings }) {
  const r = d.current, pr = r.projection, bp = d.default?.projection;
  const asOf = String(s.as_of || d.as_of);
  const option = useMemo(() => {
    if (!pr) return null;
    const at = (i: number) => addDays(asOf, i);
    const xy = (arr: number[]) => arr.map((v, i) => [at(i), v]);
    const placed = pr.orders.map((o) => ({ value: [o.placed_date, pr.position[o.placed]], order: o }));
    const arrives = pr.orders.filter((o) => o.arrives < pr.on_hand.length).map((o) => ({ value: [o.arrives_date, pr.on_hand[o.arrives]], order: o }));
    return {
      ...baseChart,
      tooltip: { trigger: "axis", confine: true, formatter: (ps: any[]) => {
        const day = ps[0].axisValue as number;
        // ECharts reads 'YYYY-MM-DD' as local midnight: take the local date back (toISOString gave the previous day in IST)
        const t = new Date(day);
        const iso = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
        const lines = [`<b>${escapeHtml(dt(iso))}</b>`];
        for (const p of ps) {
          if (p.data?.order) {
            const o = p.data.order as Order;
            lines.push(p.seriesName === "Order placed" ? `${p.marker}Order placed: ${n0(o.qty)} units (${rs(o.value)}), arrives ${escapeHtml(dt(o.arrives_date))}` : `${p.marker}Order of ${n0(o.qty)} arrives`);
          } else if (Array.isArray(p.data)) lines.push(`${p.marker}${escapeHtml(p.seriesName)}: ${n0(p.data[1])}`);
        }
        return lines.join("<br/>");
      } },
      legend: { top: 0, left: 0, textStyle: { fontSize: 11 } },
      grid: { left: 8, right: 16, top: 34, bottom: 8, containLabel: true },
      xAxis: { type: "time" },
      yAxis: { type: "value", name: "units", nameTextStyle: { fontSize: 11 } },
      series: [
        { name: "Stock in hand", type: "line", showSymbol: false, data: xy(pr.on_hand), lineStyle: { color: C.blue, width: 2 }, itemStyle: { color: C.blue },
          areaStyle: { color: C.blue, opacity: 0.08 },
          markArea: { silent: true, label: { show: false }, itemStyle: { color: "rgba(225,29,72,0.12)" }, data: pr.stockout_spans.map(([a, z]) => [{ xAxis: at(a), name: "out of stock" }, { xAxis: at(z + 1) }]) } },
        { name: "Stock position", type: "line", showSymbol: false, data: xy(pr.position), lineStyle: { color: C.green, width: 2 }, itemStyle: { color: C.green } },
        { name: "Reorder point", type: "line", showSymbol: false, data: xy(pr.rop), lineStyle: { color: C.red, type: "dashed", width: 1.5 }, itemStyle: { color: C.red } },
        { name: "Ideal stock", type: "line", showSymbol: false, data: xy(pr.ideal), lineStyle: { color: C.slate, type: "dotted", width: 1.5 }, itemStyle: { color: C.slate } },
        { name: "Order placed", type: "scatter", data: placed, symbolSize: 11, itemStyle: { color: C.orange, borderColor: "#fff", borderWidth: 1.5 }, z: 5 },
        { name: "Order arrives", type: "scatter", data: arrives, symbol: "triangle", symbolSize: 11, itemStyle: { color: C.amber, borderColor: "#fff", borderWidth: 1.5 }, z: 5 },
        ...(bp ? [{ name: "Stock in hand with the defaults", type: "line", showSymbol: false, data: xy(bp.on_hand), lineStyle: { color: C.violet, type: "dashed", width: 2 }, itemStyle: { color: C.violet } }] : []),
      ],
    };
  }, [pr, bp, asOf]);
  if (!pr) return <Card title="Stock projection"><p className="text-sm text-slate-500">No projection: {r.status}.</p></Card>;
  const buy = pr.orders.reduce((a, o) => a + o.qty, 0), value = pr.orders.reduce((a, o) => a + o.value, 0);
  return (
    <Card title={`Stock projection, ${s.horizon_months} months, applying the rule every day`}>
      <div className="h-96"><EChart option={option as any} /></div>
      <p className="mt-1 text-xs text-slate-500">
        Each day stock in hand falls by that day's forecast (never below 0: the rest is lost sales, shaded red). When the stock position (in hand + on order) is at or below that day's reorder point, an order is placed and arrives {d.overrides.mlt ?? d.saved.mlt} days later.
        {" "}Today's open PO arrives {Number(s.open_po_days) > 0 ? `after ${s.open_po_days} days` : "after the MLT"}. Forecast only, no actual sales after the as-of date.
        {" "}<b>{pr.orders.length} order{pr.orders.length === 1 ? "" : "s"}</b> ({n0(buy)} units, {rs(value)}); {pr.stockout_days ? <b className="text-red-700">{pr.stockout_days} days out of stock</b> : "never out of stock"}; ending stock in hand {n0(pr.on_hand[pr.on_hand.length - 1])}.
        {r.never_triggers && <b> The reorder point is {n0(r.rop)} (0 or less): the rule never orders this SKU, so stock just runs down.</b>}
      </p>
    </Card>
  );
}

function DecisionChart({ r, s, mlt }: { r: Run; s: Settings; mlt: number | null }) {
  if (r.status !== "OK") return <Card title="Today's decision"><p className="text-sm text-slate-500">{r.status}</p></Card>;
  const rows: [string, number, string][] = [
    ["Stock position", r.position, C.green], ["Reorder point", r.rop!, C.red], ["Ideal stock", r.ideal!, C.slate],
    [`Forecast during MLT (${mlt} days)`, r.f_mlt!, C.orange], [`Forecast during MLT + ${s.buffer_days} buffer days`, r.f_mlt_buf!, C.amber],
  ];
  const option = {
    ...baseChart,
    tooltip: { trigger: "item", valueFormatter: (v: number) => `${n1(v)} units` },
    grid: { left: 8, right: 40, top: 8, bottom: 8, containLabel: true },
    xAxis: { type: "value" }, yAxis: { type: "category", data: rows.map((x) => x[0]).reverse(), axisLabel: { fontSize: 11 } },
    series: [{ type: "bar", barMaxWidth: 22, data: rows.map(([, v, c]) => ({ value: Math.round(v * 10) / 10, itemStyle: { color: c } })).reverse(),
      label: { show: true, position: "right", formatter: (p: any) => n0(p.value), fontSize: 11 } }],
  };
  return (
    <Card title="Today's decision">
      <div className="h-56"><EChart option={option as any} /></div>
      <p className="mt-1 text-xs text-slate-500">Position <b>{n0(r.position)}</b> {r.order_now ? "≤" : ">"} reorder point <b>{n1(r.rop)}</b>: {r.order_now ? <b>order now</b> : r.watch ? "watch (above the reorder point, below ideal stock)" : "no order (at or above ideal stock)"}.
        {r.runs_out && <span className="text-red-700"> The forecast during the MLT is more than the position: it runs out before an order placed today arrives.</span>}</p>
    </Card>
  );
}

function OrdersTable({ r }: { r: Run }) {
  const orders = r.projection?.orders || [];
  return (
    <Card title="Projected orders" bodyClass="p-0">
      <div className="max-h-72 overflow-auto">
        <table className="min-w-full text-sm">
          <thead className="sticky top-0 bg-slate-50 text-left text-xs font-medium text-slate-500"><tr>
            <th className="px-3 py-2">Placed</th><th className="px-3 py-2">Arrives</th><th className="px-3 py-2 text-right">Quantity</th>
            <th className="px-3 py-2 text-right">Value</th><th className="px-3 py-2 text-right">Position / reorder point when placed</th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {orders.map((o, i) => (
              <tr key={i}><td className="px-3 py-1.5">{dt(o.placed_date)}</td><td className="px-3 py-1.5">{dt(o.arrives_date)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{n0(o.qty)}</td><td className="px-3 py-1.5 text-right tabular-nums">{rs(o.value || null)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{n0(o.position)} / {n0(o.rop)}</td></tr>
            ))}
            {!orders.length && <tr><td colSpan={5} className="px-3 py-4 text-center text-slate-500">No orders in the projection.</td></tr>}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function StepsTable({ d, s }: { d: View; s: Settings }) {
  const r = d.current, ok = r.status === "OK";
  const moq = d.overrides.moq ?? d.saved.moq, mlt = d.overrides.mlt ?? d.saved.mlt, grade = "grade" in d.overrides ? d.overrides.grade : d.saved.grade;
  const v = (x: number | null | undefined, f = n1) => (ok ? f(x) : "");
  const rows: ([string, string, string] | [string])[] = [
    ["Inputs"],
    ["C", "Grade", grade || ""], ["D", "MOQ", n0(moq)], ["E", "MLT (days)", n0(mlt)],
    ["F", "k", r.k === null ? "" : String(r.k)], ["G", "Status", r.status], ["H", "Stock position", n0(r.position)],
    ["Dates"],
    ["I", "Arrival date", ok ? dt(r.dates!.arrival) : ""], ["J", "End of ideal-stock window", ok ? dt(r.dates!.ideal_window_end) : ""],
    ["K", "End of cover after arrival", ok ? dt(r.dates!.cover_end) : ""], ["L", "End of first month after arrival", ok ? dt(r.dates!.first_month_end) : ""],
    ["How much to hold"],
    ["M", "Forecast during MLT", v(r.f_mlt)], ["N", "Forecast MLT + buffer", v(r.f_mlt_buf)], ["O", "Extra stock", v(r.extra)],
    ["P", "Ideal stock", v(r.ideal)], ["Q", "Reorder point", v(r.rop)],
    ["Decision"],
    ["R", "Order now", ok ? yn(r.order_now) : ""], ["S", "Watch list", ok ? yn(r.watch) : ""],
    ["How much to order"],
    ["T", "Stock at arrival", v(r.at_arrival)], ["U", "Forecast for the cover months", v(r.f_cover)], ["V", "Needed", v(r.needed)],
    ["W", "Suggested quantity", v(r.suggested, n0)], ["X", "Order quantity now", v(r.order_qty, n0)], ["Y", "Unit cost", rs(d.saved.cost)],
    ["Z", "Order value", ok ? rs(r.order_value) : ""],
    ["Checks"],
    ["AA", "Forecast, first month after arrival", v(r.f1_after)], ["AB", "Months of cover at arrival", ok && r.cover_at_arrival != null ? n1(r.cover_at_arrival) : ""],
    ["AC", "Below 1 month at arrival", ok && r.cover_at_arrival != null ? yn(r.cover_at_arrival < 1) : ""], ["AD", "Runs out before arrival", ok ? yn(r.runs_out) : ""],
    ["AE", "Never triggers", ok ? yn(r.never_triggers) : ""], ["AF–AH", "Forecast, next 3 calendar months", r.next3.map((x) => n1(x)).join(" · ")],
    ["AI", "Net sales, selling months", n0(r.selling)], ["AJ", "On the reorder list", yn(r.on_list)],
    ["MOQ check"],
    ["AK", "Forecast in the MOQ-check months", v(r.f_moq_months)], ["AL", "Months one MOQ lasts", ok ? (r.moq_lasts == null ? "no forecast" : n1(r.moq_lasts)) : ""],
    ["AM", "One MOQ lasts too long", ok ? yn(r.moq_flag) : ""], ["AN", "Cost of one MOQ", ok ? rs(r.moq_cost) : ""],
  ];
  const how: Record<string, string> = {
    C: "from the reorder sheet", D: "minimum order quantity", E: "order to arrival", F: `grade A ${s.k_a} · B ${s.k_b} · C ${s.k_c}`,
    G: "OK only with a grade, MOQ > 0 and MLT > 0", H: "warehouse + store + under GRN − blocked + open PO (not below 0)",
    I: "as-of + MLT", J: `I + ${s.buffer_days} buffer days`, K: `I + ${s.cover_months} months`, L: "I + 1 month",
    M: "forecast from the day after as-of to I", N: "forecast to J", O: `${Math.round(Number(s.extra_moq) * 100)}% × MOQ`, P: "N + O", Q: "P − k × MOQ",
    R: "H ≤ Q", S: "not ordering, but H < P", T: "H − M, not below 0", U: "forecast from I to K", V: "U − T",
    W: "larger of MOQ and V, rounded up", X: "W when R = YES", Y: "", Z: "X × Y",
    AA: "forecast from I to L", AB: "T ÷ AA (blank when AA = 0)", AC: "AB < 1", AD: "M > H", AE: "Q ≤ 0", "AF–AH": "calendar months from the as-of date",
    AI: `last ${s.selling_lookback} complete months`, AJ: "can be ordered and AI > 0",
    AK: `forecast from I for ${s.moq_months} months`, AL: "MOQ ÷ average monthly forecast in the 12 months after I", AM: "AK < MOQ", AN: "MOQ × unit cost",
  };
  return (
    <Card title="Every step of the calculation (the Reorder Calc sheet, columns C–AN)" bodyClass="p-0">
      <table className="min-w-full text-sm">
        <thead className="bg-slate-50 text-left text-xs font-medium text-slate-500"><tr>
          <th className="w-14 px-3 py-2">Col</th><th className="px-3 py-2">Step</th><th className="px-3 py-2 text-right">Value</th><th className="px-3 py-2">How</th></tr></thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((x, i) => x.length === 1
            ? <tr key={i} className="bg-slate-50"><td colSpan={4} className="px-3 py-1 text-xs font-semibold text-slate-600">{x[0]}</td></tr>
            : <tr key={i}><td className="px-3 py-1 font-mono text-xs text-slate-500">{x[0]}</td><td className="px-3 py-1">{x[1]}</td>
                <td className="px-3 py-1 text-right tabular-nums">{x[2]}</td><td className="px-3 py-1 text-xs text-slate-500">{how[x[0]]}</td></tr>)}
        </tbody>
      </table>
    </Card>
  );
}
