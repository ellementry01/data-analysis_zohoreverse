import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import GridLayout, { Layout, WidthProvider } from "react-grid-layout";
import type * as echarts from "echarts";
import { ArrowLeft, ChevronLeft, ClipboardCheck, Copy, Download, Filter, GripHorizontal, Image, LayoutTemplate, Maximize2, MessageSquareText, Pencil, Plus, Printer, RefreshCw, Settings2, Trash2, X } from "lucide-react";
import { api, Dashboard, DashFilter, emptySpec, QueryResult, QuerySpec, Report, SpecFilter, truncatedNote, Widget } from "../api/client";
import { AssistantPanel, DrillState } from "../components/AssistantPanel";
import { Insights, IssueBrief, IssueStrip, TileIssueBadge, WorthALook } from "../components/DataNotes";
import { ChartView, CHART_TYPES, PointClick } from "../components/Chart";
import { exportPng } from "../components/ResultPanel";
import { addToSpec, DateRangePicker, fieldMap, FieldList, fieldOptions, SpecShelves, withAliases } from "../components/SpecBuilder";
import { Badge, Button, cx, ErrorBox, inputCls, Label, Modal, Select, Spinner, Tabs, useAsync, useDismiss, useToast } from "../components/ui";
import { describeRange, fmtDateLabel } from "../lib/format";
import { useWs } from "./WorkspaceLayout";

const Grid = WidthProvider(GridLayout);

interface DrillStep { label: string; filters: SpecFilter[]; dimension?: any; time_range?: any }

/** Keyed by dashboard, so switching dashboards starts clean: the assistant's conversation, focus,
 *  drills and a pending "worth a look" question never carry over to another dashboard. */
export default function DashboardView() {
  const { dashId } = useParams();
  return <DashboardViewInner key={dashId} />;
}

function DashboardViewInner() {
  const { dashId } = useParams();
  const { ws, base, canEdit, model } = useWs();
  const toast = useToast();
  const q = useAsync(() => api.get<Dashboard>(`/workspaces/${ws.id}/dashboards/${dashId}`), [ws.id, dashId]);
  const me = useAsync(() => api.get<{ features?: { dashboard_chat?: boolean; agent_loop?: boolean; memory?: boolean; data_issues?: boolean } }>("/me"), []);
  // Dashboard chat: switched on per phase, and admins only until real sign-in exists (AI_ASSISTANTS_PLAN.md Phase 3)
  const chatAvailable = !!me.data?.features?.dashboard_chat && ws.role === "admin";
  const [chatOpen, setChatOpen] = useState(false);
  const [focus, setFocus] = useState<Widget | null>(null);
  // a "worth a look" question waiting for the assistant; cleared once asked so reopening the chat does not ask it again
  const [pending, setPending] = useState<{ text: string; n: number } | null>(null);
  const pendingSeq = useRef(0);
  // Phase 5: known data issues on this dashboard and "worth a look" (computed after the data changed; no AI)
  const insights = useAsync(() => (me.data?.features?.data_issues && q.data?.key
    ? api.get<Insights>(`/workspaces/${ws.id}/dashboards/key/${encodeURIComponent(q.data.key)}/insights`)
    : Promise.resolve(null)), [ws.id, q.data?.key, me.data?.features?.data_issues]);
  const issuesByWidget = useMemo(() => {
    const out: Record<number, IssueBrief[]> = {};
    for (const i of insights.data?.issues || []) for (const w of i.widget_ids) (out[w] ||= []).push(i);
    return out;
  }, [insights.data]);
  const [drills, setDrills] = useState<DrillState>({});
  const onDrill = useCallback((wid: number, steps: { field: string; value: any }[]) => setDrills((d) => ({ ...d, [wid]: steps })), []);
  const [edit, setEdit] = useState(false);
  const [filterValues, setFilterValues] = useState<Record<string, any>>({});
  const [compare, setCompare] = useState<string>("");
  const [tick, setTick] = useState(0);
  const [editing, setEditing] = useState<Widget | "new" | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [full, setFull] = useState<Widget | null>(null);
  const layoutTimer = useRef<any>(null);
  const pendingLayout = useRef<Layout[] | null>(null);
  const d = q.data;

  useEffect(() => {
    if (d) setFilterValues(Object.fromEntries(d.filters.map((f) => [f.id, f.value])));
  }, [d?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const activeFilters = useMemo(() => (d?.filters || []).map((f) => ({ ...f, value: f.id in filterValues ? filterValues[f.id] : f.value })), [d?.filters, filterValues]);
  // 3 Dec 2026 (owner): one stock day, and which stock groups have no record on it ("no stock record", never zero)
  const asOf = activeFilters.find((f) => f.type === "as_of");
  const groupF = activeFilters.find((f) => f.type === "values" && f.missing_note);
  const valuesUrl = (field: string, extra = "") => `/workspaces/${ws.id}/dashboards/${d?.id}/values?field=${encodeURIComponent(field)}${extra}`;
  const onDay = (f: DashFilter) => `&as_of_field=${encodeURIComponent(f.field)}${f.value ? `&as_of=${f.value}` : ""}`;
  const present = useAsync(() => (d && asOf && groupF ? api.get<any[]>(valuesUrl(groupF.field, onDay(asOf))) : Promise.resolve(null)),
    [d?.id, asOf?.field, asOf?.value, groupF?.field, tick]);
  const allGroups = useAsync(() => (d && asOf && groupF ? api.get<any[]>(valuesUrl(groupF.field)) : Promise.resolve(null)), [d?.id, groupF?.field, tick]);
  const newestDays = useAsync(() => (d && asOf && !asOf.value ? api.get<any[]>(valuesUrl(asOf.field, onDay(asOf))) : Promise.resolve(null)),
    [d?.id, asOf?.field, asOf?.value, tick]);
  const noRecord = (w: Widget) => {
    // While the answer for this day is loading or failed, hide nothing (review 3 Dec). Only tiles that show stock on
    // one day can lack a record; a trend keeps its own dates (as in apply_dashboard_filters).
    if (!asOf || !groupF || !present.data || present.loading || present.error) return false;
    const latest = asOf.field.replace(/\.[^.]+$/, ".is_latest");
    if (!(w.spec.filters || []).some((f) => f.field === latest || f.field === asOf.field)) return false;
    const groups = tileGroups(w, groupF);
    return !!groups && groups.length > 0 && !groups.some((g) => present.data!.includes(g));
  };
  const stockDay = asOf && d ? {
    day: (asOf.value as string | null) || null, newest: (newestDays.data || []).map((x) => String(x).slice(0, 10)).sort(),
    missing: groupF && present.data && allGroups.data && !present.loading && !present.error
      ? (groupF.value?.length ? groupF.value : allGroups.data).filter((g: any) => !present.data!.includes(g)) : [],
  } : null;

  // Save a moved or resized tile (debounced). Anything that reloads the dashboard first saves a pending
  // move, or the reload would bring back the old position and the grid would snap the tile back.
  const flushLayout = async () => {
    clearTimeout(layoutTimer.current);
    const layout = pendingLayout.current;
    pendingLayout.current = null;
    if (!layout || !d) return;
    await api.put(`/workspaces/${ws.id}/dashboards/${d.id}/layout`, layout.map((l) => ({ id: Number(l.i), x: l.x, y: l.y, w: l.w, h: l.h })))
      .catch((e) => toast("error", e.message));
  };
  const reload = () => flushLayout().then(() => q.reload());
  const onLayout = (layout: Layout[]) => {
    if (!edit || !d) return;
    pendingLayout.current = layout;
    clearTimeout(layoutTimer.current);
    layoutTimer.current = setTimeout(flushLayout, 500);
  };
  const saveDefaults = async () => {
    if (!d) return;
    try {
      await api.put(`/workspaces/${ws.id}/dashboards/${d.id}`, { name: d.name, description: d.description, is_template: d.is_template, filters: activeFilters });
      toast("success", "Current filter values saved as the dashboard defaults");
    } catch (e: any) {
      toast("error", e.message);
    }
  };
  const removeWidget = async (w: Widget) => {
    if (!confirm(`Remove "${w.title}"?`)) return;
    await api.del(`/workspaces/${ws.id}/dashboards/${dashId}/widgets/${w.id}`);
    reload();
  };
  const saveAsTemplate = async () => {
    if (!d) return;
    const copy = await api.post<Dashboard>(`/workspaces/${ws.id}/dashboards/${d.id}/duplicate?name=${encodeURIComponent("Template: " + d.name)}`);
    await api.put(`/workspaces/${ws.id}/dashboards/${copy.id}`, { name: copy.name, description: copy.description, filters: copy.filters, is_template: true });
    toast("success", "Saved as template");
  };
  const duplicate = async () => {
    if (!d) return;
    const copy = await api.post<Dashboard>(`/workspaces/${ws.id}/dashboards/${d.id}/duplicate`);
    toast("success", `Created "${copy.name}"`);
  };

  if (q.error) return <ErrorBox error={q.error} />;
  if (!d) return <Spinner />;
  const layout: Layout[] = d.widgets.map((w) => ({ i: String(w.id), x: w.layout.x ?? 0, y: w.layout.y ?? 0, w: w.layout.w ?? 6, h: w.layout.h ?? 4, minW: 2, minH: 2 }));

  return (
    <div className={chatOpen ? "lg:flex lg:items-start lg:gap-4" : ""}>
    <div className="min-w-0 flex-1">
      <div className="no-print mb-3 flex flex-wrap items-center gap-2">
        <Link to={`${base}/dashboards`} className="text-slate-400 hover:text-slate-700"><ArrowLeft className="h-4 w-4" /></Link>
        {edit ? (
          <input className={inputCls + " max-w-sm text-lg font-semibold"} defaultValue={d.name}
            onBlur={(e) => e.target.value !== d.name && api.put(`/workspaces/${ws.id}/dashboards/${d.id}`, { ...d, name: e.target.value, filters: d.filters }).then(reload)} />
        ) : <h1 className="text-xl font-semibold text-slate-900">{d.name}</h1>}
        {d.is_template && <Badge tone="violet">template</Badge>}
        <div className="ml-auto flex flex-wrap gap-2">
          {d.key === "stock" && !edit && (
            <Link to={`${base}/reorder`} title="What to order for the Bagru warehouse, by the owner's reorder rules"
              className="inline-flex items-center gap-1.5 rounded-md bg-brand-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-brand-700">
              <ClipboardCheck className="h-3.5 w-3.5" /> Check availability
            </Link>
          )}
          {chatAvailable && <Button size="sm" variant={chatOpen ? "primary" : "secondary"} onClick={() => setChatOpen(!chatOpen)} title="Ask the dashboard's assistant"><MessageSquareText className="h-3.5 w-3.5" /> Ask</Button>}
          <Button size="sm" onClick={() => setTick((t) => t + 1)} title="Refresh data"><RefreshCw className="h-3.5 w-3.5" /></Button>
          <Button size="sm" onClick={() => window.print()} title="Print or save as PDF"><Printer className="h-3.5 w-3.5" /> PDF</Button>
          {canEdit && <Button size="sm" onClick={duplicate}><Copy className="h-3.5 w-3.5" /> Duplicate</Button>}
          {canEdit && <Button size="sm" onClick={saveAsTemplate}><LayoutTemplate className="h-3.5 w-3.5" /> Save as template</Button>}
          {canEdit && edit && <Button size="sm" onClick={() => setFiltersOpen(true)}><Settings2 className="h-3.5 w-3.5" /> Filters</Button>}
          {canEdit && edit && <Button size="sm" onClick={() => setEditing("new")}><Plus className="h-3.5 w-3.5" /> Add widget</Button>}
          {canEdit && <Button size="sm" variant={edit ? "primary" : "secondary"} onClick={() => { setEdit(!edit); if (edit) reload(); }}><Pencil className="h-3.5 w-3.5" /> {edit ? "Done" : "Edit"}</Button>}
        </div>
      </div>
      <h1 className="mb-2 hidden text-xl font-semibold print:block">{d.name}</h1>
      {d.description && <p className="mb-3 max-w-6xl whitespace-pre-line text-xs leading-relaxed text-slate-500">{d.description}</p>}
      {insights.data && <IssueStrip issues={insights.data.issues} widgetTitles={Object.fromEntries(d.widgets.map((w) => [w.id, w.title]))} />}
      {insights.data && !edit && <div className="no-print"><WorthALook data={insights.data.worth_a_look}
        onAsk={chatAvailable ? (text) => { setFocus(null); setChatOpen(true); setPending({ text, n: ++pendingSeq.current }); } : undefined} /></div>}

      <div className="no-print mb-3 flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-white px-3 py-2 shadow-card">
        <Filter className="h-4 w-4 text-slate-400" />
        {activeFilters.map((f) => (
          <div key={f.id} className="flex items-center gap-1.5 text-sm">
            <span className="text-xs font-medium text-slate-500">{f.label}</span>
            {f.type === "date_range" ? (
              <DateRangePicker value={f.value} presets={model.date_presets} onChange={(v) => setFilterValues({ ...filterValues, [f.id]: v })} />
            ) : f.type === "as_of" ? (
              <AsOfFilter wsId={ws.id} dashId={d.id} filter={f} onChange={(v) => setFilterValues({ ...filterValues, [f.id]: v })} />
            ) : (
              <ValuesFilter wsId={ws.id} dashId={d.id} filter={f} onChange={(v) => setFilterValues({ ...filterValues, [f.id]: v })} />
            )}
          </div>
        ))}
        {activeFilters.some((f) => f.type === "date_range") && (
          <div className="flex items-center gap-1.5 text-sm">
            <span className="text-xs font-medium text-slate-500">Compare</span>
            <Select className="!w-auto" value={compare} onChange={setCompare} placeholder="Off" options={[{ value: "previous_period", label: "Previous period" }, { value: "previous_year", label: "Last year" }]} />
          </div>
        )}
        {canEdit && <button onClick={saveDefaults} className="ml-auto text-xs text-brand-600 hover:underline">Save as default view</button>}
      </div>
      {stockDay && <StockDayNote {...stockDay} />}
      <div className="mb-2 hidden text-xs text-slate-500 print:block">Filters: {activeFilters.map((f) => `${f.label}: ${f.type === "date_range" ? describeRange(f.value) : f.type === "as_of" ? (f.value || "newest stock day") : (f.value || []).join(", ") || "All"}`).join(" · ")}</div>

      {d.widgets.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-300 bg-white p-12 text-center text-sm text-slate-500">
          This dashboard is empty. {canEdit && <button className="text-brand-600" onClick={() => { setEdit(true); setEditing("new"); }}>Add a widget</button>}
        </div>
      ) : (
        <Grid className="layout -mx-2" layout={layout} cols={12} rowHeight={64} margin={[12, 12]} isDraggable={edit} isResizable={edit}
          draggableHandle=".drag-handle" onLayoutChange={onLayout} compactType="vertical">
          {d.widgets.map((w) => (
            <div key={String(w.id)}>
              <WidgetCard w={w} dashId={d.id} filters={activeFilters} compare={compare} tick={tick} edit={edit} issues={issuesByWidget[w.id] || []}
                noRecord={!edit && noRecord(w)}
                onEdit={() => setEditing(w)} onRemove={() => removeWidget(w)} onFull={() => setFull(w)}
                onAsk={chatAvailable ? () => { setFocus(w); setChatOpen(true); } : undefined} onDrill={onDrill} />
            </div>
          ))}
        </Grid>
      )}

      {editing && <WidgetEditor dash={d} widget={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); reload(); }} />}
      {filtersOpen && <FiltersEditor dash={d} onClose={() => setFiltersOpen(false)} onSaved={() => { setFiltersOpen(false); reload(); }} />}
      {full && (
        <Modal open wide title={fillTitle(full.title, activeFilters)} onClose={() => setFull(null)}>
          <div className="h-[60vh]">{noRecord(full) ? <NoRecord /> : <WidgetBody w={full} dashId={d.id} filters={activeFilters} compare={compare} tick={tick} />}</div>
        </Modal>
      )}
    </div>
    {chatOpen && d.key && (
      <AssistantPanel wsId={ws.id} base={base} dash={d} filters={activeFilters} drill={drills} focus={focus}
        onClearFocus={() => setFocus(null)} onClose={() => { setChatOpen(false); setFocus(null); }}
        streaming={!!me.data?.features?.agent_loop} memory={!!me.data?.features?.agent_loop && !!me.data?.features?.memory}
        pendingQuestion={pending} onPendingAsked={() => setPending(null)} />
    )}
    </div>
  );
}

const fmtDay = (iso: string) => new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const isMonthEnd = (iso: string) => new Date(Date.parse(iso + "T00:00:00Z") + 86400000).getUTCDate() === 1;

/** A title may name a filter: "{group|Warehouse} stock value" shows the values picked in filter "group", else "Warehouse". */
function fillTitle(title: string, filters: DashFilter[]): string {
  return title.replace(/\{(\w+)\|([^}]*)\}/g, (_, id, fallback) => {
    const v = filters.find((f) => f.id === id)?.value;
    const vals: any[] = Array.isArray(v) ? v : v ? [v] : [];
    return !vals.length ? fallback : vals.length <= 3 ? vals.join(" + ") : `${vals.length} groups`;
  });
}

/** The stock groups a tile shows: the groups picked in the filter, else the tile's own group filter; null = all groups. */
function tileGroups(w: Widget, groupF: DashFilter): any[] | null {
  if (groupF.value?.length) return groupF.value;
  const own = (w.spec.filters || []).find((f) => f.field === groupF.field);
  if (!own) return null;
  return own.op === "in" ? (own.value as any[]) : own.op === "eq" ? [own.value] : null;
}

function NoRecord() {
  return <div className="flex h-full items-center justify-center px-2 text-center text-xs text-slate-500">No stock record for this date</div>;
}

function StockDayNote({ day, newest, missing }: { day: string | null; newest: string[]; missing: any[] }) {
  const span = newest.length ? (newest.length === 1 ? fmtDay(newest[0]) : `${fmtDay(newest[0])} – ${fmtDay(newest[newest.length - 1])}`) : "…";
  return (
    <div className="no-print mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm shadow-card">
      <span className="font-semibold text-slate-800">Stock as of {day ? fmtDay(day) : span}</span>
      <span className="text-xs text-slate-500">{day ? (isMonthEnd(day) ? "month-end stock day" : "saved stock day") : "each source's newest stock day"}
        {" "}· value at today's unit cost</span>
      {missing.length > 0 && <span className="text-xs font-medium text-amber-700">No stock record for this date: {missing.join(", ")}</span>}
    </div>
  );
}

function AsOfFilter({ wsId, dashId, filter, onChange }: { wsId: number; dashId: number; filter: DashFilter; onChange: (v: string | null) => void }) {
  const days = useAsync(() => api.get<any[]>(`/workspaces/${wsId}/dashboards/${dashId}/values?field=${encodeURIComponent(filter.field)}&newest_first=true`), [wsId, dashId, filter.field]);
  const list = Array.from(new Set((days.data || []).map((x) => String(x).slice(0, 10)))).sort().reverse();
  return (
    <select value={filter.value || ""} onChange={(e) => onChange(e.target.value || null)} className={cx(inputCls, "w-auto")}>
      <option value="">Newest{list[0] ? ` (${fmtDay(list[0])})` : ""}</option>
      {list.map((x) => <option key={x} value={x}>{fmtDay(x)}{isMonthEnd(x) ? " · month-end" : ""}</option>)}
    </select>
  );
}

function ValuesFilter({ wsId, dashId, filter, onChange }: { wsId: number; dashId: number; filter: DashFilter; onChange: (v: any[]) => void }) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => { setOpen(false); setSearch(""); });
  const vals = useAsync(() => (open ? api.get<any[]>(`/workspaces/${wsId}/dashboards/${dashId}/values?field=${encodeURIComponent(filter.field)}`) : Promise.resolve([])), [open, filter.field]);
  const sel: any[] = filter.value || [];
  const all = vals.data || [];
  const shown = search ? all.filter((v) => String(v).toLowerCase().includes(search.toLowerCase())) : all;
  const summary = !sel.length ? "All" : sel.length <= 2 ? sel.join(", ") : `${sel.length} selected`;
  return (
    <div ref={box} className="relative">
      <button onClick={() => setOpen(!open)} aria-expanded={open} title={sel.join(", ") || undefined}
        className={cx(inputCls, "w-auto min-w-[120px] max-w-[260px] truncate text-left")}>{summary}</button>
      {open && (
        <div className="absolute z-30 mt-1 w-64 rounded-md border border-slate-200 bg-white p-2 shadow-lg">
          <div className="mb-1 flex items-center justify-between text-xs">
            <button className="text-brand-600 disabled:text-slate-300" disabled={!sel.length} onClick={() => onChange([])}>Clear</button>
            <button onClick={() => { setOpen(false); setSearch(""); }} aria-label="Close"><X className="h-3.5 w-3.5" /></button>
          </div>
          {all.length > 8 && <input autoFocus className={cx(inputCls, "mb-1 py-1 text-xs")} placeholder="Search…" value={search} onChange={(e) => setSearch(e.target.value)} />}
          <div className="max-h-60 overflow-auto">
            {vals.loading && <div className="text-xs text-slate-400">Loading…</div>}
            {!vals.loading && shown.length === 0 && <div className="py-1 text-xs text-slate-400">{search ? "No match" : "No values"}</div>}
            {shown.map((v) => (
              <label key={String(v)} className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 text-sm hover:bg-slate-50">
                <input type="checkbox" checked={sel.includes(v)} onChange={(e) => onChange(e.target.checked ? [...sel, v] : sel.filter((x) => x !== v))} /> {String(v)}
              </label>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}


/** Apply a drill step's date window: override the dashboard date filter, or add one if the board has none. */
function withDrillRange(filters: DashFilter[], last?: DrillStep): DashFilter[] {
  if (!last?.time_range) return filters;
  if (filters.some((f) => f.type === "date_range")) return filters.map((f) => (f.type === "date_range" ? { ...f, value: last.time_range } : f));
  return [...filters, { id: "__drill", type: "date_range", label: "Drill", field: "@time", value: last.time_range }];
}

function useWidgetData(w: Widget, dashId: number, filters: DashFilter[], compare: string, tick: number, drill: DrillStep[]) {
  const { ws } = useWs();
  const [res, setRes] = useState<QueryResult | null>(null);
  const [err, setErr] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const key = JSON.stringify([w.spec, filters, compare, tick, drill]);
  useEffect(() => {
    let alive = true;
    setLoading(true);
    const last = drill[drill.length - 1];
    const fl = withDrillRange(filters, last);
    api.post<QueryResult>(`/workspaces/${ws.id}/dashboards/${dashId}/widgets/${w.id}/data`, {
      filters: fl, drill: drill.flatMap((s) => s.filters), drill_dimension: last?.dimension || null, compare: compare || (w.spec.compare ?? null),
    }).then((r) => { if (alive) { setRes(r); setErr(null); } }).catch((e) => alive && setErr(e)).finally(() => alive && setLoading(false));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return { res, err, loading };
}

function nextDrill(w: Widget, model: any, p: PointClick, depth: number): DrillStep | null {
  const spec = w.spec;
  const dim = spec.dimensions[0];
  if (!dim || p.value === null || p.value === undefined) return null;
  const path: string[] = w.options?.drill_path || [];
  const lbl = p.column.type === "date" ? fmtDateLabel(p.value, p.column.grain) : String(p.value);
  if (p.column.type === "date" && p.column.grain && p.column.grain !== "day") {
    const s = new Date(String(p.value).slice(0, 10) + "T00:00:00");
    const e = new Date(s);
    const g = p.column.grain;
    if (g === "year") e.setFullYear(e.getFullYear() + 1); else if (g === "quarter") e.setMonth(e.getMonth() + 3); else if (g === "month") e.setMonth(e.getMonth() + 1); else e.setDate(e.getDate() + 7);
    e.setDate(e.getDate() - 1);
    const iso = (x: Date) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
    const nextGrain = ({ year: "month", quarter: "month", month: "day", week: "day" } as any)[g];
    return { label: lbl, filters: [], time_range: { from: iso(s), to: iso(e) }, dimension: { ...dim, grain: nextGrain, alias: dim.alias } };
  }
  const field = depth === 0 ? dim.field : (path[depth - 1] || dim.field);
  if (field === "@time") return null;
  const nextField = path[depth];
  const fm = fieldMap(model);
  const fallback = !nextField && field.split(".")[0] === "products" && fm.has("products.product_name") && field !== "products.product_name" ? "products.product_name" : null;
  return { label: lbl, filters: [{ field, op: "in", value: [p.value] }], dimension: nextField || fallback ? { field: nextField || fallback } : undefined };
}

function WidgetBody({ w, dashId, filters, compare, tick, drill = [], onPoint, onChart }:
  { w: Widget; dashId: number; filters: DashFilter[]; compare: string; tick: number; drill?: DrillStep[]; onPoint?: (p: PointClick) => void; onChart?: (c: echarts.ECharts) => void }) {
  const { res, err, loading } = useWidgetData(w, dashId, filters, compare, tick, drill);
  if (err) return <div className="p-2 text-xs text-red-600">{err.message}</div>;
  if (!res) return <div className="flex h-full items-center justify-center text-xs text-slate-400">Loading…</div>;
  const type = w.chart_type === "kpi" || drill.length === 0 ? w.chart_type : ["pie", "donut", "heatmap", "pivot"].includes(w.chart_type) ? "bar" : w.chart_type;
  return (
    <div className={cx("h-full", loading && "opacity-60")}>
      <ChartView type={type} res={res} onPoint={onPoint} onReady={onChart} />
    </div>
  );
}

function WidgetCard({ w, dashId, filters, compare, tick, edit, onEdit, onRemove, onFull, onAsk, onDrill, issues = [], noRecord = false }:
  { w: Widget; dashId: number; filters: DashFilter[]; compare: string; tick: number; edit: boolean; onEdit: () => void; onRemove: () => void; onFull: () => void; noRecord?: boolean;
    onAsk?: () => void; onDrill?: (wid: number, steps: { field: string; value: any }[]) => void; issues?: IssueBrief[] }) {
  const { ws, model } = useWs();
  const toast = useToast();
  const [drill, setDrill] = useState<DrillStep[]>([]);
  useEffect(() => {
    // tell the dashboard's assistant which values this widget is drilled into (date drills change the period instead)
    onDrill?.(w.id, drill.flatMap((s) => s.filters.map((f) => ({ field: f.field, value: Array.isArray(f.value) ? f.value[0] : f.value }))));
  }, [drill, w.id, onDrill]);
  const chart = useRef<echarts.ECharts | null>(null);
  const onPoint = useCallback((p: PointClick) => {
    if (edit || w.chart_type === "kpi") return;
    const step = nextDrill(w, model, p, drill.length);
    if (step) setDrill((d) => [...d, step]);
  }, [edit, w, model, drill.length]);
  const csv = () => {
    const last = drill[drill.length - 1];
    const fl = withDrillRange(filters, last);
    api.post<QueryResult>(`/workspaces/${ws.id}/dashboards/${dashId}/widgets/${w.id}/data`, { filters: fl, drill: drill.flatMap((s) => s.filters), drill_dimension: last?.dimension || null })
      .then((r) => api.download(`/workspaces/${ws.id}/query/export?format=xlsx`, r.applied_spec, `${w.title}.xlsx`))
      .then((cut) => { const note = truncatedNote(cut); if (note) toast("info", note); })
      .catch((e) => toast("error", e.message || "Export failed"));
  };
  return (
    <div className="group relative flex h-full flex-col rounded-lg border border-slate-200 bg-white shadow-card">
      <div className={cx("flex items-center gap-1.5 border-b border-slate-100 px-3 py-1.5", edit && "drag-handle bg-slate-50")}>
        {edit && <GripHorizontal className="h-3.5 w-3.5 text-slate-400" />}
        {drill.length > 0 && <button onClick={() => setDrill(drill.slice(0, -1))} className="text-brand-600" title="Back"><ChevronLeft className="h-4 w-4" /></button>}
        <div className={cx("min-w-0 flex-1 text-sm font-semibold text-slate-700", w.chart_type === "kpi" ? "line-clamp-2 leading-tight" : "truncate")} title={w.title}>
          {edit ? w.title : fillTitle(w.title, filters)}{drill.map((s, i) => <span key={i} className="font-normal text-brand-600"> › {s.label}</span>)}
        </div>
        <TileIssueBadge issues={issues} />
        {/* On screens with a mouse the tile's buttons float over the title only while hovered, so narrow tiles keep their full title */}
        <div className={cx("no-print flex items-center gap-0.5 text-slate-400", !edit &&
          "[@media(hover:hover)]:absolute [@media(hover:hover)]:right-1.5 [@media(hover:hover)]:top-1 [@media(hover:hover)]:rounded [@media(hover:hover)]:bg-white [@media(hover:hover)]:px-1 [@media(hover:hover)]:py-0.5 [@media(hover:hover)]:opacity-0 [@media(hover:hover)]:shadow-sm group-hover:opacity-100 focus-within:opacity-100")}>
          {!["kpi", "table", "pivot"].includes(w.chart_type) && <button onClick={() => exportPng(chart.current, w.title)} title="Download PNG" className="rounded p-0.5 hover:bg-slate-100 hover:text-slate-700"><Image className="h-3.5 w-3.5" /></button>}
          <button onClick={csv} title="Export data to Excel" className="rounded p-0.5 hover:bg-slate-100 hover:text-slate-700"><Download className="h-3.5 w-3.5" /></button>
          {onAsk && !edit && <button onClick={onAsk} title="Ask about this" aria-label={`Ask about ${w.title}`} className="rounded p-0.5 hover:bg-slate-100 hover:text-brand-600"><MessageSquareText className="h-3.5 w-3.5" /></button>}
          <button onClick={onFull} title="Expand" className="rounded p-0.5 hover:bg-slate-100 hover:text-slate-700"><Maximize2 className="h-3.5 w-3.5" /></button>
          {edit && <button onClick={onEdit} title="Edit" className="rounded p-0.5 hover:bg-slate-100 hover:text-slate-700"><Pencil className="h-3.5 w-3.5" /></button>}
          {edit && <button onClick={onRemove} title="Remove" className="rounded p-0.5 hover:bg-red-50 hover:text-red-600"><Trash2 className="h-3.5 w-3.5" /></button>}
        </div>
      </div>
      <div className="min-h-0 flex-1 p-2">
        {noRecord ? <NoRecord /> : <WidgetBody w={w} dashId={dashId} filters={filters} compare={compare} tick={tick} drill={drill} onPoint={onPoint} onChart={(c) => (chart.current = c)} />}
      </div>
    </div>
  );
}

function WidgetEditor({ dash, widget, onClose, onSaved }: { dash: Dashboard; widget: Widget | null; onClose: () => void; onSaved: () => void }) {
  const { ws, model } = useWs();
  const toast = useToast();
  const [tab, setTab] = useState(widget ? "build" : "build");
  const [title, setTitle] = useState(widget?.title || "");
  const [chart, setChart] = useState(widget?.chart_type || "bar");
  const [spec, setSpec] = useState<QuerySpec>(widget ? { ...emptySpec(), ...widget.spec } : emptySpec());
  const [drillPath, setDrillPath] = useState<string>((widget?.options?.drill_path || []).join(","));
  const [reportId, setReportId] = useState("");
  const [busy, setBusy] = useState(false);
  const reports = useAsync(() => api.get<Report[]>(`/workspaces/${ws.id}/reports`), [ws.id]);
  const save = async () => {
    setBusy(true);
    try {
      const options = { ...(widget?.options || {}), drill_path: drillPath.split(",").map((s) => s.trim()).filter(Boolean) };
      if (tab === "report" && reportId) {
        const r = reports.data!.find((x) => String(x.id) === reportId)!;
        await api.post(`/workspaces/${ws.id}/dashboards/${dash.id}/widgets`, { title: title || r.name, chart_type: r.chart_type, report_id: r.id, options });
      } else {
        // no layout: the tile's position belongs to the layout save (the widget here may hold a pre-drag position)
        const body = { title: title || "Chart", chart_type: chart, spec: withAliases(spec, model), options };
        if (widget) await api.put(`/workspaces/${ws.id}/dashboards/${dash.id}/widgets/${widget.id}`, body);
        else await api.post(`/workspaces/${ws.id}/dashboards/${dash.id}/widgets`, body);
      }
      onSaved();
    } catch (e: any) {
      toast("error", e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open wide title={widget ? "Edit widget" : "Add widget"} onClose={onClose}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={save} loading={busy}>Save widget</Button></>}>
      {!widget && <Tabs value={tab} onChange={setTab} tabs={[{ id: "build", label: "Build" }, { id: "report", label: "From saved report" }]} />}
      <div className="mt-3 grid gap-3">
        <div className="grid grid-cols-2 gap-3">
          <div><Label>Title</Label><input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} /></div>
          {tab === "build" && <div><Label>Visualization</Label><Select value={chart} onChange={setChart} options={CHART_TYPES.map((c) => ({ value: c.id, label: c.label }))} /></div>}
        </div>
        {tab === "report" ? (
          <Select value={reportId} onChange={setReportId} placeholder="Choose a report…" options={(reports.data || []).map((r) => ({ value: String(r.id), label: `${r.name} (${r.chart_type})` }))} />
        ) : (
          <div className="grid gap-3 md:grid-cols-[220px_1fr]">
            <div className="h-[420px]"><FieldList model={model} spec={spec} onAdd={(s, p) => setSpec(addToSpec(spec, model, s, p))} /></div>
            <div className="max-h-[420px] overflow-y-auto pr-1"><SpecShelves model={model} spec={withAliases(spec, model)} onChange={setSpec} /></div>
          </div>
        )}
        <div><Label hint="comma-separated fields, e.g. products.category,products.product_name">Drill-down path</Label>
          <input className={inputCls} value={drillPath} onChange={(e) => setDrillPath(e.target.value)} list="field-refs" />
          <datalist id="field-refs">{fieldOptions(model).map((o) => <option key={o.value} value={o.value} />)}</datalist>
        </div>
      </div>
    </Modal>
  );
}

function FiltersEditor({ dash, onClose, onSaved }: { dash: Dashboard; onClose: () => void; onSaved: () => void }) {
  const { ws, model } = useWs();
  const toast = useToast();
  const [filters, setFilters] = useState<DashFilter[]>(dash.filters);
  const save = async () => {
    try {
      await api.put(`/workspaces/${ws.id}/dashboards/${dash.id}`, { name: dash.name, description: dash.description, is_template: dash.is_template, filters });
      onSaved();
    } catch (e: any) {
      toast("error", e.message);
    }
  };
  const fm = fieldMap(model);
  return (
    <Modal open title="Dashboard filters" onClose={onClose} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={save}>Save</Button></>}>
      <p className="mb-3 text-xs text-slate-500">Filters apply to every widget whose data is related to the chosen field. Date filters use each widget's own date column unless you pick one.</p>
      <div className="grid gap-2">
        {filters.map((f, i) => (
          <div key={f.id} className="flex items-center gap-2 rounded-md border border-slate-200 p-2">
            <Badge tone={f.type === "date_range" ? "amber" : "blue"}>{f.type === "date_range" ? "date" : "values"}</Badge>
            <input className={inputCls} value={f.label} onChange={(e) => setFilters(filters.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))} />
            <span className="w-48 truncate text-xs text-slate-500">{f.field === "@time" ? "each widget's date" : fm.get(f.field)?.label || f.field}</span>
            <button onClick={() => setFilters(filters.filter((_, j) => j !== i))} className="text-slate-400 hover:text-red-600"><Trash2 className="h-4 w-4" /></button>
          </div>
        ))}
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2">
        <Button size="sm" onClick={() => setFilters([...filters, { id: `d${Date.now()}`, type: "date_range", label: "Date range", field: "@time", value: null }])}><Plus className="h-3 w-3" /> Date range filter</Button>
        <Select value="" placeholder="+ Values filter on…" onChange={(v) => v && setFilters([...filters, { id: `v${Date.now()}`, type: "values", label: fm.get(v)?.label || v, field: v, value: [] }])}
          options={fieldOptions(model, (f) => f.type === "text")} />
      </div>
    </Modal>
  );
}
