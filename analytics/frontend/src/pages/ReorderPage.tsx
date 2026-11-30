import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Download, LayoutDashboard, List, PackageCheck, Search, SlidersHorizontal } from "lucide-react";
import { api, currentUser } from "../api/client";
import { EChart } from "../components/Chart";
import { Badge, Button, Card, cx, Empty, ErrorBox, inputCls, Modal, PageHeader, Spinner, Tabs, useAsync, useToast } from "../components/ui";
import { fmtNumber } from "../lib/format";
import { useWs } from "./WorkspaceLayout";

interface Row {
  sku_code: string; product_name: string | null; grade: string | null; category: string; material: string; status: string; factory: string | null;
  calc_status: string; order_now: "YES" | "NO" | null; watch_list: boolean | null; order_qty: number; suggested_qty: number | null;
  order_value: number | null; stock_position: number | null; reorder_point: number | null; ideal_stock: number | null;
  stock_at_arrival: number | null; cover_months_at_arrival: number | null; below_one_month_at_arrival: boolean | null;
  stockout_before_arrival: boolean | null; never_triggers: boolean | null; moq: number | null; mlt_days: number | null;
  next_3_months: (number | null)[]; unit_cost: number | null; forecast_method: string; growth_factor: number | null;
}
interface Settings {
  buffer_days: number; extra_moq_share: number; k_a: number; k_b: number; k_c: number; cover_months: number;
  growth_min: number; growth_max: number; review_cycle: string;
}
interface Table {
  as_of: string | null; stock_as_of?: string; data_through?: string | null; planning_sheet_date?: string | null; settings: Settings; rows: Row[];
  kpis: { skus_to_order: number; units_to_order: number; order_value: number; order_value_missing_cost: number; watch_list: number;
          stockout_before_arrival: number; never_triggers: number; not_calculated: number; skus_checked: number };
  options: Record<"grade" | "category" | "material" | "status", string[]>;
}
interface Detail extends Row {
  inputs: { warehouse_qty: number; store_qty: number; stock_under_grn_qty: number; blocked_qty: number; open_po_qty: number; open_po_count: number | null;
            next_po_due_date: string | null; overdue_po_qty: number | null; units_sold_12m: number | null };
  growth_note: string; as_of: string; can_be_ordered: boolean;
  steps: { forecast_mlt: number; forecast_ideal_window: number; extra_stock: number; k: number; forecast_after_arrival: number; needed: number;
           one_month_level: number; buffer_days: number; cover_months: number; extra_moq_share: number } | null;
  forecast_months: { month: string; units: number }[]; history: { month: string; units: number }[];
  projection: { points: { date: string; day: number; without_order: number; with_order: number }[]; ideal_stock: number; reorder_point: number;
                one_month_level: number; order_date: string | null; arrival_date: string | null } | null;
}
interface DQ { sku_code: string; product_name: string | null; lifecycle_status: string; issue: string; detail: string; factory_name?: string | null }

const n0 = (v: number | null | undefined) => (v === null || v === undefined ? "–" : fmtNumber(v, undefined, false));
const mon = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { month: "short", year: "numeric" });
const day = (iso: string | null | undefined) => (iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "–");

/** Reorder check for the Bagru warehouse: what to order this week, worked out by the owner's rules
 * (docs/AVAILABILITY_PLAN_V2.md). Every number can be opened to see the formula behind it. */
export default function ReorderPage() {
  const { ws, base } = useWs();
  const toast = useToast();
  const t = useAsync(() => api.get<Table>(`/workspaces/${ws.id}/reorder`), [ws.id]);
  const dashes = useAsync(() => api.get<{ id: number; key?: string | null }[]>(`/workspaces/${ws.id}/dashboards`), [ws.id]);
  const stockId = (dashes.data || []).find((x) => x.key === "stock")?.id;
  // always opens on the dashboard; the switch beside the filters changes to the list
  const [view, setView] = useState<"dashboard" | "list">("dashboard");
  const [tab, setTab] = useState("list");
  const [q, setQ] = useState("");
  const [f, setF] = useState({ grade: "", category: "", material: "", status: "", order_now: "" });
  const [open, setOpen] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const rows = useMemo(() => (t.data?.rows || []).filter((r) =>
    (!f.grade || r.grade === f.grade) && (!f.category || r.category === f.category) && (!f.material || r.material === f.material)
    && (!f.status || r.status === f.status)
    && (!f.order_now || (f.order_now === "WATCH" ? r.watch_list : f.order_now === "NA" ? r.order_now === null : r.order_now === f.order_now))
    && (!q.trim() || `${r.sku_code} ${r.product_name || ""}`.toLowerCase().includes(q.trim().toLowerCase()))), [t.data, f, q]);

  if (t.error && String(t.error).includes("not imported")) {
    return <div><PageHeader title="Stock availability" /><Empty icon={<PackageCheck className="h-6 w-6" />} title="The reorder data is not imported yet">
      Run <code>python scripts/configure_warehouse_workspace.py</code> to import the warehouse's reorder views.</Empty></div>;
  }
  if (t.error) return <div><PageHeader title="Stock availability" /><ErrorBox error={t.error} /></div>;
  if (t.loading || !t.data) return <Spinner label="Working out the reorder list…" />;
  const d = t.data;
  const k = kpisOf(rows);

  const exportCsv = async () => {
    try {
      const res = await fetch(`/api/workspaces/${ws.id}/reorder/export.csv`, { headers: { "X-User-Email": currentUser() } });
      if (!res.ok) throw new Error(`Export failed (${res.status})`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a"); a.href = url; a.download = "reorder-list.csv"; a.click(); URL.revokeObjectURL(url);
    } catch (e: any) { toast("error", e.message || "Export failed"); }
  };

  return (
    <div>
      <PageHeader title="Stock availability"
        subtitle={<>What to order for the <b>Bagru warehouse</b>, from retail sales (all channels except B2B orders to a business), net of returns.
          Worked out on data up to <b>{day(d.as_of)}</b>; reviewed {d.settings.review_cycle}. Open any row to see how its numbers were worked out.</>}
        actions={<>
          {stockId && <Link to={`${base}/dashboards/${stockId}`} className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"><ArrowLeft className="h-4 w-4" /> Stock dashboard</Link>}
          <Button onClick={exportCsv}><Download className="h-4 w-4" /> Order list (CSV)</Button>
          {ws.role === "admin" && <Button onClick={() => setSettingsOpen(true)}><SlidersHorizontal className="h-4 w-4" /> Settings</Button>}
        </>} />

      <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-6">
        <Tile label="SKUs to order this week" value={n0(k.skus_to_order)} tone="red" onClick={() => { setTab("list"); setView("list"); setF({ ...f, order_now: "YES" }); }} />
        <Tile label="Units to order" value={n0(k.units_to_order)} />
        <Tile label="Order value (at cost)" value={`₹${fmtNumber(k.order_value)}`} note={k.order_value_missing_cost ? `${k.order_value_missing_cost} SKUs have no cost` : undefined} />
        <Tile label="On the watch list" value={n0(k.watch_list)} tone="amber" onClick={() => { setTab("list"); setView("list"); setF({ ...f, order_now: "WATCH" }); }} />
        <Tile label="Run out before arrival" value={n0(k.stockout_before_arrival)} tone="red" />
        <Tile label="Never trigger an order" value={n0(k.never_triggers)} note="reorder point is 0 or less" />
      </div>
      {k.not_calculated > 0 && <div className="mb-3 text-xs text-amber-800">{k.not_calculated} SKUs could not be worked out (no grade, MOQ or MLT): see Data quality.</div>}

      <Tabs tabs={[{ id: "list", label: "Availability" }, { id: "dq", label: "Data quality" }]} value={tab} onChange={setTab} />

      {tab === "list" && (
        <div className="mt-3">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <div className="relative min-w-[12rem] flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-4 w-4 text-slate-400" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search SKU or product" className={cx(inputCls, "pl-8")} />
            </div>
            <Sel label="Grade" value={f.grade} options={d.options.grade} onChange={(v) => setF({ ...f, grade: v })} />
            <Sel label="Category" value={f.category} options={d.options.category} onChange={(v) => setF({ ...f, category: v })} />
            <Sel label="Material" value={f.material} options={d.options.material} onChange={(v) => setF({ ...f, material: v })} />
            <Sel label="Status" value={f.status} options={d.options.status} onChange={(v) => setF({ ...f, status: v })} />
            <select value={f.order_now} onChange={(e) => setF({ ...f, order_now: e.target.value })} className="rounded-md border border-slate-300 px-2 py-1.5 text-sm">
              <option value="">Order now: all</option><option value="YES">Order now: YES</option><option value="NO">Order now: NO</option>
              <option value="WATCH">Watch list</option><option value="NA">Not worked out</option>
            </select>
            <span className="text-xs text-slate-500">{rows.length} of {d.rows.length} SKUs</span>
            <div role="group" aria-label="View" className="ml-auto inline-flex rounded-full border border-slate-300 bg-slate-100 p-0.5 text-sm">
              {([["dashboard", "Dashboard", LayoutDashboard], ["list", "List", List]] as const).map(([id, label, Icon]) => (
                <button key={id} onClick={() => setView(id)} aria-pressed={view === id}
                  className={cx("inline-flex items-center gap-1.5 rounded-full px-3 py-1 font-medium", view === id ? "bg-white text-brand-700 shadow-sm" : "text-slate-600 hover:text-slate-900")}>
                  <Icon className="h-3.5 w-3.5" /> {label}</button>
              ))}
            </div>
          </div>
          {view === "dashboard" && <ReorderCharts rows={rows} onOpen={setOpen} />}
          {view === "list" && <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="min-w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs font-medium text-slate-500"><tr>
                {["SKU", "Product", "Grade", "Order now", "Order qty", "Stock position", "Reorder point", "Ideal stock", "Stock at arrival", "Cover at arrival (months)", "MOQ", "MLT (days)", "Forecast: next 3 months"]
                  .map((h, i) => <th key={h} className={cx("px-3 py-2", i >= 4 && i <= 12 && "text-right")}>{h}</th>)}
              </tr></thead>
              <tbody className="divide-y divide-slate-100">
                {rows.slice(0, 600).map((r) => (
                  <tr key={r.sku_code} onClick={() => setOpen(r.sku_code)} className="cursor-pointer hover:bg-brand-50">
                    <td className="whitespace-nowrap px-3 py-1.5 font-mono text-xs"><Link to={`${base}/reorder/sku/${encodeURIComponent(r.sku_code)}`} onClick={(e) => e.stopPropagation()}
                      className="text-brand-700 hover:underline" title="Open the SKU dashboard">{r.sku_code}</Link></td>
                    <td className="max-w-[18rem] truncate px-3 py-1.5" title={r.product_name || ""}>{r.product_name}</td>
                    <td className="px-3 py-1.5">{r.grade || "–"}</td>
                    <td className="px-3 py-1.5">
                      {r.order_now === "YES" ? <Badge tone="red">YES</Badge> : r.watch_list ? <Badge tone="amber">Watch</Badge>
                        : r.order_now === "NO" ? <Badge>NO</Badge> : <span className="text-xs text-slate-400" title={r.calc_status}>{r.calc_status}</span>}
                      {r.stockout_before_arrival && <span className="ml-1 text-[11px] text-red-700" title="Forecast sales during the lead time exceed the stock position">runs out</span>}
                    </td>
                    <td className="px-3 py-1.5 text-right font-medium">{r.order_now === "YES" ? n0(r.order_qty) : "–"}</td>
                    <td className="px-3 py-1.5 text-right">{n0(r.stock_position)}</td>
                    <td className="px-3 py-1.5 text-right">{n0(r.reorder_point)}</td>
                    <td className="px-3 py-1.5 text-right">{n0(r.ideal_stock)}</td>
                    <td className="px-3 py-1.5 text-right">{n0(r.stock_at_arrival)}</td>
                    <td className={cx("px-3 py-1.5 text-right", r.below_one_month_at_arrival && "text-amber-700")}>{r.cover_months_at_arrival ?? "–"}</td>
                    <td className="px-3 py-1.5 text-right">{n0(r.moq)}</td>
                    <td className="px-3 py-1.5 text-right">{n0(r.mlt_days)}</td>
                    <td className="whitespace-nowrap px-3 py-1.5 text-right text-xs text-slate-600">{r.next_3_months.length ? r.next_3_months.map(n0).join(" · ") : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rows.length === 0 && <div className="p-6 text-center text-sm text-slate-500">No SKUs match these filters.</div>}
          </div>}
          <p className="mt-2 text-xs text-slate-500">Stock position = warehouse + store + stock under GRN − blocked + open PO quantity. Store stock and stock under GRN are not counted yet
            (Bagru warehouse only; stock under GRN has no data source yet). Blocked = unusable + allocated stock from Expand's Stock Listing (company-wide). Stock is from the {day(d.stock_as_of || d.as_of)} report; the planning sheet (grade, MOQ, MLT) is dated {day(d.planning_sheet_date)}.</p>
        </div>
      )}

      {tab === "dq" && <DataQuality wsId={ws.id} onOpen={(s) => setOpen(s)} />}

      {open && <DetailModal wsId={ws.id} sku={open} skuLink={`${base}/reorder/sku/${encodeURIComponent(open)}`} onClose={() => setOpen(null)} />}
      {settingsOpen && <SettingsModal wsId={ws.id} value={d.settings} onClose={() => setSettingsOpen(false)} onSaved={() => { setSettingsOpen(false); t.reload(); }} />}
      <span className="hidden">{base}</span>
    </div>
  );
}

function Tile({ label, value, note, tone, onClick }: { label: string; value: string; note?: string; tone?: "red" | "amber"; onClick?: () => void }) {
  return (
    <button onClick={onClick} disabled={!onClick}
      className={cx("rounded-lg border border-slate-200 bg-white p-3 text-left shadow-sm", onClick && "hover:border-brand-300")}>
      <div className="text-xs text-slate-500">{label}</div>
      <div className={cx("mt-1 text-2xl font-semibold", tone === "red" ? "text-red-700" : tone === "amber" ? "text-amber-700" : "text-slate-900")}>{value}</div>
      {note && <div className="mt-0.5 text-[11px] text-slate-500">{note}</div>}
    </button>
  );
}

function Sel({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (v: string) => void }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} className="max-w-[11rem] rounded-md border border-slate-300 px-2 py-1.5 text-sm">
      <option value="">{label}: all</option>{options.map((o) => <option key={o} value={o}>{o}</option>)}
    </select>
  );
}

function DataQuality({ wsId, onOpen }: { wsId: number; onOpen: (sku: string) => void }) {
  const q = useAsync(() => api.get<DQ[]>(`/workspaces/${wsId}/reorder/data-quality`), [wsId]);
  const [issue, setIssue] = useState("");
  if (q.error) return <ErrorBox error={q.error} />;
  if (q.loading || !q.data) return <Spinner />;
  const counts = q.data.reduce<Record<string, number>>((m, r) => ({ ...m, [r.issue]: (m[r.issue] || 0) + 1 }), {});
  const shown = q.data.filter((r) => !issue || r.issue === issue);
  return (
    <div className="mt-3">
      <div className="mb-3 flex flex-wrap gap-2">
        {Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([k, v]) => (
          <button key={k} onClick={() => setIssue(issue === k ? "" : k)}
            className={cx("rounded-full border px-3 py-1 text-xs", issue === k ? "border-brand-400 bg-brand-50 text-brand-700" : "border-slate-200 bg-white text-slate-700 hover:border-brand-300")}>
            {k} <b>{v}</b></button>
        ))}
      </div>
      <p className="mb-2 text-xs text-slate-500">Discontinued and hold SKUs are never ordered; they are listed here so nothing is hidden. SKUs missing a grade, MOQ or MLT get no order quantity until the reorder sheet is fixed.</p>
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="min-w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs font-medium text-slate-500"><tr><th className="px-3 py-2">Issue</th><th className="px-3 py-2">SKU</th><th className="px-3 py-2">Product</th><th className="px-3 py-2">Detail</th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {shown.slice(0, 700).map((r, i) => (
              <tr key={i} className="hover:bg-slate-50">
                <td className="whitespace-nowrap px-3 py-1.5">{r.issue}</td>
                <td className="px-3 py-1.5 font-mono text-xs">{r.lifecycle_status === "CONTINUED" ? <button className="text-brand-700 hover:underline" onClick={() => onOpen(r.sku_code)}>{r.sku_code}</button> : r.sku_code}</td>
                <td className="max-w-[20rem] truncate px-3 py-1.5">{r.product_name}</td>
                <td className="px-3 py-1.5 text-slate-600">{r.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {shown.length === 0 && <div className="p-6 text-center text-sm text-slate-500">Nothing to fix.</div>}
      </div>
    </div>
  );
}

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-md border border-slate-200 p-3">
      <div className="text-xs font-semibold text-slate-500">STEP {n} · {title}</div>
      <div className="mt-1 text-sm text-slate-800">{children}</div>
    </div>
  );
}

function DetailModal({ wsId, sku, skuLink, onClose }: { wsId: number; sku: string; skuLink: string; onClose: () => void }) {
  const q = useAsync(() => api.get<Detail>(`/workspaces/${wsId}/reorder/${encodeURIComponent(sku)}`), [wsId, sku]);
  const d = q.data;
  const s = d?.steps;
  return (
    <Modal open wide onClose={onClose} title={<span>{sku} <span className="font-normal text-slate-600">{d?.product_name}</span></span>} footer={<><Link to={skuLink} className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50">Open SKU dashboard</Link>
      <Button onClick={onClose}>Close</Button></>}>
      {q.error && <ErrorBox error={q.error} />}
      {(q.loading || !d) && !q.error && <Spinner />}
      {d && (
        <div className="grid gap-3">
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
            <Badge tone={d.order_now === "YES" ? "red" : d.watch_list ? "amber" : "slate"}>{d.order_now === "YES" ? "Order now" : d.watch_list ? "Watch list" : d.order_now === "NO" ? "No order" : d.calc_status}</Badge>
            <span>Grade {d.grade || "–"}</span><span>MOQ {n0(d.moq)}</span><span>MLT {n0(d.mlt_days)} days</span><span>{d.factory || "factory unknown"}</span>
            {d.order_now === "YES" && <span className="font-semibold text-slate-900">Order {n0(d.order_qty)} units{d.order_value !== null ? ` (₹${fmtNumber(d.order_value)})` : ""}</span>}
          </div>
          {d.projection && (
            <Card title="Projected stock, next 6 months">
              <div className="h-64"><EChart option={chartOption(d)} /></div>
              <p className="mt-1 text-xs text-slate-500">Stock position falls by the forecast sales. The dashed line adds the order, which arrives after the MLT.</p>
            </Card>
          )}
          {d.calc_status !== "OK" && <div className="rounded-md bg-amber-50 p-3 text-sm text-amber-900">No order quantity: {d.calc_status}. Fix it in the reorder sheet.</div>}
          {s && (
            <div className="grid gap-2 md:grid-cols-2">
              <Step n={1} title="Sales forecast">{d.forecast_method}. {d.growth_factor !== null && <>Growth factor: {d.growth_note}. </>}
                Next months: {d.forecast_months.slice(0, 7).map((m) => `${mon(m.month)} ${n0(m.units)}`).join(", ")}.</Step>
              <Step n={2} title="Stock position"><b>{n0(d.stock_position)}</b> = warehouse {n0(d.inputs.warehouse_qty)} + store {n0(d.inputs.store_qty)} + under GRN {n0(d.inputs.stock_under_grn_qty)} − blocked {n0(d.inputs.blocked_qty)} + open POs {n0(d.inputs.open_po_qty)}
                {d.inputs.overdue_po_qty ? <span className="text-amber-700"> ({n0(d.inputs.overdue_po_qty)} of it is past its due date)</span> : null}.</Step>
              <Step n={3} title="Ideal stock"><b>{n0(d.ideal_stock)}</b> = forecast for the next {d.mlt_days} + {s.buffer_days} days ({n0(s.forecast_ideal_window)}) + {s.extra_moq_share * 100}% of MOQ ({n0(s.extra_stock)}).</Step>
              <Step n={4} title="Order trigger"><b>Reorder point {n0(d.reorder_point)}</b> = ideal {n0(d.ideal_stock)} − {s.k} × MOQ {n0(d.moq)}. Stock position {n0(d.stock_position)} is {d.order_now === "YES" ? "at or below it: order now" : d.watch_list ? "above it but below ideal: watch list" : "above ideal: no order"}.</Step>
              <Step n={5} title="Order quantity">Stock at arrival = {n0(d.stock_position)} − forecast during MLT ({n0(s.forecast_mlt)}) = <b>{n0(d.stock_at_arrival)}</b>.
                Needed = next {s.cover_months} months after arrival ({n0(s.forecast_after_arrival)}) − {n0(d.stock_at_arrival)} = {n0(s.needed)}. Order = larger of MOQ {n0(d.moq)} and needed = <b>{n0(d.suggested_qty)}</b>{d.order_now === "YES" ? "" : " (only if you order)"}.</Step>
              <Step n={6} title="Checks">Cover at arrival: {d.cover_months_at_arrival ?? "–"} months{d.below_one_month_at_arrival ? " (below 1 month)" : ""}.
                Runs out before arrival: {d.stockout_before_arrival ? "YES" : "NO"}. Never triggers: {d.never_triggers ? "YES (reorder point is 0 or less)" : "NO"}.</Step>
            </div>
          )}
          {d.history.length > 0 && <div className="text-xs text-slate-500">Net units sold, last months: {d.history.slice(-9).map((m) => `${mon(m.month)} ${n0(m.units)}`).join(", ")}.</div>}
        </div>
      )}
    </Modal>
  );
}

function chartOption(d: Detail): any {
  const p = d.projection!;
  const line = (name: string, color: string, value: number) => ({ yAxis: value, name, lineStyle: { color, type: "dashed" as const }, label: { formatter: `${name} ${Math.round(value)}`, position: "insideEndTop" as const } });
  const vert = (name: string, date: string) => ({ xAxis: date, name, lineStyle: { color: "#475569", type: "solid" as const }, label: { formatter: name, position: "insideEndTop" as const } });
  return {
    tooltip: { trigger: "axis" }, legend: { top: 0 }, grid: { left: 50, right: 20, top: 30, bottom: 30 },
    xAxis: { type: "time" },
    // the ideal, reorder-point and 1-month lines must fit even when stock is far below them
    yAxis: { type: "value", min: 0, max: Math.ceil(Math.max(p.ideal_stock, p.reorder_point, p.one_month_level, ...p.points.map((x) => x.with_order)) * 1.15) || undefined },
    series: [
      { name: "Stock position", type: "line", showSymbol: false, data: p.points.map((x) => [x.date, x.without_order]), color: "#2856c4",
        markLine: { symbol: "none", data: [line("Ideal", "#14b8a6", p.ideal_stock), line("Reorder point", "#e11d48", p.reorder_point), line("1 month", "#f59e0b", p.one_month_level),
          ...(p.order_date ? [vert("Order", p.order_date)] : []), ...(p.arrival_date ? [vert("Arrival", p.arrival_date)] : [])] } },
      ...(p.order_date ? [{ name: "With the order", type: "line", showSymbol: false, lineStyle: { type: "dashed" }, data: p.points.map((x) => [x.date, x.with_order]), color: "#14b8a6" }] : []),
    ],
  };
}

const FIELDS: { key: keyof Settings; label: string; hint: string; step: number }[] = [
  { key: "buffer_days", label: "Buffer (safety stock), days", hint: "added to the MLT", step: 1 },
  { key: "extra_moq_share", label: "Extra stock, share of MOQ", hint: "0.5 = 50% of MOQ, all SKUs", step: 0.05 },
  { key: "k_a", label: "Order trigger, grade A (× MOQ)", hint: "reorder point = ideal − this × MOQ", step: 0.05 },
  { key: "k_b", label: "Order trigger, grade B (× MOQ)", hint: "", step: 0.05 },
  { key: "k_c", label: "Order trigger, grade C (× MOQ)", hint: "", step: 0.05 },
  { key: "cover_months", label: "Target cover after arrival, months", hint: "months of forecast sales", step: 1 },
  { key: "growth_min", label: "Growth factor, minimum", hint: "", step: 0.05 },
  { key: "growth_max", label: "Growth factor, maximum", hint: "", step: 0.1 },
];

function SettingsModal({ wsId, value, onClose, onSaved }: { wsId: number; value: Settings; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [v, setV] = useState<Record<string, string>>(Object.fromEntries(FIELDS.map((f) => [f.key, String(value[f.key])])));
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      await api.put(`/workspaces/${wsId}/reorder/settings`, Object.fromEntries(FIELDS.map((f) => [f.key, Number(v[f.key])])));
      toast("success", "Settings saved: the list is recalculated"); onSaved();
    } catch (e: any) { toast("error", e.message || "Could not save"); setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} title="Reorder settings" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy} onClick={save}>Save and recalculate</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        {FIELDS.map((f) => (
          <label key={f.key} className="text-sm">
            <span className="block text-slate-700">{f.label}</span>
            <input type="number" step={f.step} value={v[f.key]} onChange={(e) => setV({ ...v, [f.key]: e.target.value })} className={inputCls} />
            {f.hint && <span className="text-[11px] text-slate-500">{f.hint}</span>}
          </label>
        ))}
      </div>
      <p className="mt-3 text-xs text-slate-500">Review cycle: {value.review_cycle}. Changes apply to everyone and are recorded in the audit log.</p>
    </Modal>
  );
}

function kpisOf(rows: Row[]) {
  const yes = rows.filter((r) => r.order_now === "YES");
  return {
    skus_to_order: yes.length, units_to_order: yes.reduce((a, r) => a + r.order_qty, 0),
    order_value: yes.reduce((a, r) => a + (r.order_value || 0), 0), order_value_missing_cost: yes.filter((r) => r.order_value === null).length,
    watch_list: rows.filter((r) => r.watch_list).length, stockout_before_arrival: rows.filter((r) => r.stockout_before_arrival).length,
    never_triggers: rows.filter((r) => r.never_triggers).length, not_calculated: rows.filter((r) => r.calc_status !== "OK").length,
  };
}

const TONE = { red: "#e11d48", amber: "#f59e0b", green: "#14b8a6", slate: "#94a3b8", blue: "#2856c4" };

/** The dashboard view of the same filtered SKUs the list shows. */
function ReorderCharts({ rows, onOpen }: { rows: Row[]; onOpen: (sku: string) => void }) {
  const yes = rows.filter((r) => r.order_now === "YES");
  const sumBy = (list: Row[], key: (r: Row) => string, val: (r: Row) => number, top = 12) =>
    Object.entries(list.reduce<Record<string, number>>((m, r) => { const k = key(r); m[k] = (m[k] || 0) + val(r); return m; }, {}))
      .sort((a, b) => b[1] - a[1]).slice(0, top);
  const status = [
    ["Order now", yes.length, TONE.red], ["Watch list", rows.filter((r) => r.watch_list).length, TONE.amber],
    ["No order needed", rows.filter((r) => r.order_now === "NO" && !r.watch_list).length, TONE.green],
    ["Not worked out", rows.filter((r) => r.order_now === null).length, TONE.slate],
  ] as const;
  const bars = (data: [string, number][], color: string, horizontal = false, money = false): any => {
    const d = horizontal ? [...data].reverse() : data;
    const fmt = (v: number) => (money ? `₹${fmtNumber(v)}` : fmtNumber(v, undefined, false));
    return {
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: fmt }, grid: { left: horizontal ? 150 : 50, right: 24, top: 10, bottom: horizontal ? 20 : 50 },
      [horizontal ? "yAxis" : "xAxis"]: { type: "category", data: d.map((x) => x[0]), axisLabel: { interval: 0, width: horizontal ? 140 : 70, overflow: "truncate", rotate: horizontal ? 0 : 25 } },
      [horizontal ? "xAxis" : "yAxis"]: { type: "value", axisLabel: { formatter: (v: number) => fmtNumber(v) } },
      series: [{ type: "bar", data: d.map((x) => x[1]), itemStyle: { color }, barMaxWidth: 26 }],
    };
  };
  const cover = (() => {
    const calc = rows.filter((r) => r.calc_status === "OK" && r.cover_months_at_arrival !== null);
    const b = [["0 (out)", (c: number) => c <= 0], ["Under 1", (c: number) => c > 0 && c < 1], ["1 to 2", (c: number) => c >= 1 && c < 2], ["2 to 4", (c: number) => c >= 2 && c < 4], ["4 or more", (c: number) => c >= 4]] as const;
    return b.map(([label, fn]) => [label, calc.filter((r) => fn(r.cover_months_at_arrival as number)).length] as [string, number]);
  })();
  const topOrders = [...yes].sort((a, b) => (b.order_value || 0) - (a.order_value || 0)).slice(0, 15);
  if (rows.length === 0) return <div className="rounded-lg border border-slate-200 bg-white p-6 text-center text-sm text-slate-500">No SKUs match these filters.</div>;
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <Card title="SKUs by order status"><div className="h-64">
        <EChart option={{ tooltip: { trigger: "item" }, legend: { bottom: 0 },
          series: [{ type: "pie", radius: ["45%", "70%"], center: ["50%", "45%"], label: { formatter: "{b}: {c}" },
            data: status.map(([name, value, color]) => ({ name, value, itemStyle: { color } })) }] }} /></div></Card>
      <Card title="Order value by grade (at cost)"><div className="h-64">
        <EChart option={bars(sumBy(yes, (r) => `Grade ${r.grade || "?"}`, (r) => r.order_value || 0, 5).sort((a, b) => a[0].localeCompare(b[0])), TONE.blue, false, true)} /></div></Card>
      <Card title="Biggest orders this week (₹, top 15) — click a bar to open"><div className="h-80">
        <EChart onClick={(p) => { const r = topOrders[topOrders.length - 1 - p.dataIndex]; if (r) onOpen(r.sku_code); }}
          option={bars(topOrders.map((r) => [`${r.sku_code} ${r.product_name || ""}`.slice(0, 34), r.order_value || 0]), TONE.red, true, true)} /></div></Card>
      <Card title="Units to order by factory"><div className="h-80">
        <EChart option={bars(sumBy(yes, (r) => r.factory || "Factory unknown", (r) => r.order_qty), TONE.blue, true)} /></div></Card>
      <Card title="Units to order by category"><div className="h-64">
        <EChart option={bars(sumBy(yes, (r) => r.category, (r) => r.order_qty), TONE.blue)} /></div></Card>
      <Card title="Months of cover when the order would arrive (SKUs)"><div className="h-64">
        <EChart option={bars(cover, TONE.amber)} /></div></Card>
    </div>
  );
}