import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import models as m
from ..db import get_session
from ..deps import admin, current_user, editor, viewer
from ..serializers import dashboard_out, glossary_out, iso, metric_out, report_out, rule_out, widget_out
from ..services.analytics import QueryExecutionError, QueryError, UnsafeSQLError, insights, run_spec, suggest_chart
from ..services import dashboards as dash_svc
from ..services import audit, permissions, rate_limit
from ..services.catalog import load_catalog
from ..services.executor import log_query, run_readonly
from ..services.expressions import ExpressionError, validate_expression
from ..services.filters import PRESETS
from ..services.naming import is_ident, slugify
from ..services.nlq import assistant
from ..services.nlq.vocab import is_id_column, label_column
from ..services.spec import Filter, QuerySpec
from ..services.sql_safety import validate_select
from .data import tabular_response

router = APIRouter(prefix="/api/workspaces/{ws_id}", tags=["analysis"])
CHART_TYPES = {"kpi", "line", "bar", "hbar", "stacked_bar", "area", "pie", "donut", "table", "pivot", "scatter", "heatmap", "combo"}


def _run(db, ws, spec: QuerySpec, user: str, source: str = "chart") -> dict:
    cat = load_catalog(db, ws)
    try:
        return run_spec(db, cat, spec, user, source=source)
    except (QueryError, UnsafeSQLError, QueryExecutionError, ValueError) as e:
        raise HTTPException(400, str(e))


# ----------------------------------------------------------------------------------------------- model / fields

@router.get("/model")
def model(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    """Everything a chart builder or assistant UI needs: datasets, fields, reachability, metrics, presets."""
    cat = load_catalog(db, ws)
    datasets = []
    for ds in cat.datasets.values():
        reach = [cat.datasets[i].slug for i in cat.parent_paths(ds.id) if i != ds.id]
        datasets.append({
            "id": ds.id, "slug": ds.slug, "name": ds.name, "kind": ds.kind, "row_count": ds.row_count,
            "default_date_column": ds.default_date, "label_column": label_column(ds), "lookups": reach,
            "fields": [{"ref": f"{ds.slug}.{c.name}", "name": c.name, "label": c.label, "type": c.type, "derived": c.derived,
                        "role": "measure" if c.type in ("integer", "decimal") and not is_id_column(c.name) else "dimension"}
                       for c in ds.columns.values()],
        })
    return {"datasets": datasets, "metrics": [metric_out(x) for x in cat.metrics.values()], "date_presets": PRESETS,
            "relationships": [{"from": f"{cat.datasets[e.from_ds].slug}.{e.from_col}", "to": f"{cat.datasets[e.to_ds].slug}.{e.to_col}"}
                              for e in cat.edges if e.from_ds in cat.datasets and e.to_ds in cat.datasets]}


@router.post("/query")
def query(spec: QuerySpec, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session), user: str = Depends(current_user)):
    return _run(db, ws, spec, user)


@router.post("/query/export")
def query_export(spec: QuerySpec, format: str = Query("csv", pattern="^(csv|xlsx)$"), ws: m.Workspace = Depends(viewer),
                 db: Session = Depends(get_session), user: str = Depends(current_user)):
    res = _run(db, ws, spec, user)
    # the report's own row cap (the query engine's) is reported with the download, as on screen
    return tabular_response("report", [c["label"] for c in res["columns"]], res["rows"], format,
                            row_limit=res["row_count"] if res["truncated"] else None)


# ----------------------------------------------------------------------------------------------- reports

class ReportIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    chart_type: str = "bar"
    spec: QuerySpec
    options: dict = Field(default_factory=dict)


@router.get("/reports")
def list_reports(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return [report_out(r) for r in db.query(m.Report).filter_by(workspace_id=ws.id).order_by(m.Report.updated_at.desc())]


def _check_chart(ct: str):
    if ct not in CHART_TYPES:
        raise HTTPException(400, f"Unknown chart type {ct}")


@router.post("/reports", status_code=201)
def create_report(body: ReportIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session), user: str = Depends(current_user)):
    _check_chart(body.chart_type)
    _run(db, ws, body.spec, user)  # validates the spec against the current model
    r = m.Report(workspace_id=ws.id, name=body.name, description=body.description, chart_type=body.chart_type,
                 spec=body.spec.model_dump(), options=body.options)
    db.add(r)
    db.commit()
    return report_out(r)


def _report(db, ws, rid) -> m.Report:
    r = db.get(m.Report, rid)
    if not r or r.workspace_id != ws.id:
        raise HTTPException(404, "Report not found")
    return r


@router.get("/reports/{rid}")
def get_report(rid: int, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return report_out(_report(db, ws, rid))


@router.put("/reports/{rid}")
def update_report(rid: int, body: ReportIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session), user: str = Depends(current_user)):
    _check_chart(body.chart_type)
    r = _report(db, ws, rid)
    _run(db, ws, body.spec, user)
    r.name, r.description, r.chart_type, r.spec, r.options = body.name, body.description, body.chart_type, body.spec.model_dump(), body.options
    db.commit()
    return report_out(r)


@router.delete("/reports/{rid}", status_code=204)
def delete_report(rid: int, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    db.delete(_report(db, ws, rid))
    db.commit()


# ----------------------------------------------------------------------------------------------- dashboards

class DashboardIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    filters: list[dict] = Field(default_factory=list)
    is_template: bool = False
    # Stable key: derived from the name when omitted on create; kept as is when omitted on update (a rename keeps it).
    key: str | None = Field(default=None, max_length=80)
    domain: str | None = Field(default=None, max_length=30)


class WidgetIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    chart_type: str = "bar"
    spec: QuerySpec | None = None
    report_id: int | None = None
    options: dict = Field(default_factory=dict)
    layout: dict = Field(default_factory=dict)


class LayoutItem(BaseModel):
    id: int
    x: int
    y: int
    w: int
    h: int


@router.get("/dashboards")
def list_dashboards(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    q = db.query(m.Dashboard).filter_by(workspace_id=ws.id).order_by(m.Dashboard.updated_at.desc())
    return [dashboard_out(d, full=False) for d in permissions.visible_dashboards(db, ws, q)]


@router.post("/dashboards", status_code=201)
def create_dashboard(body: DashboardIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    try:
        key = dash_svc.new_key(db, ws.id, body.name, body.key)
        domain = dash_svc.check_domain(body.domain or "")
    except dash_svc.DashboardKeyError as e:
        raise HTTPException(400, str(e))
    d = m.Dashboard(workspace_id=ws.id, name=body.name, key=key, domain=domain, description=body.description,
                    filters=_clean_filters(body.filters), is_template=body.is_template)
    db.add(d)
    db.commit()
    return dashboard_out(d)


def _dashboard(db, ws, did) -> m.Dashboard:
    d = db.get(m.Dashboard, did)
    if not d or d.workspace_id != ws.id or not permissions.can_see_dashboard(db, ws, d):
        raise HTTPException(404, "Dashboard not found")
    return d


@router.get("/dashboards/key/{key}")
def get_dashboard_by_key(key: str, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    d = db.query(m.Dashboard).filter_by(workspace_id=ws.id, key=key).one_or_none()
    if not d or not permissions.can_see_dashboard(db, ws, d):
        raise HTTPException(404, "Dashboard not found")
    return dashboard_out(d)


def _clean_filters(filters: list[dict]) -> list[dict]:
    out = []
    for i, f in enumerate(filters):
        if f.get("type") not in ("date_range", "values", "as_of"):
            raise HTTPException(400, "Dashboard filters must be of type date_range, values or as_of")
        if f["type"] == "as_of" and (not f.get("field") or (dash_svc.filter_is_set(f.get("value")) and not dash_svc.valid_day(f["value"]))):
            raise HTTPException(400, "An as_of filter needs a field and a value of YYYY-MM-DD (or none for the newest day)")
        out.append({"id": f.get("id") or f"f{i}", "type": f["type"], "label": f.get("label") or f.get("field", ""),
                    "field": f.get("field") or "@time", "value": f.get("value")}
                   | ({"missing_note": True} if f["type"] == "values" and f.get("missing_note") else {}))
    return out


@router.get("/dashboards/{did}")
def get_dashboard(did: int, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return dashboard_out(_dashboard(db, ws, did))


@router.put("/dashboards/{did}")
def update_dashboard(did: int, body: DashboardIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    d = _dashboard(db, ws, did)
    try:
        if body.key is not None and body.key != d.key:
            dash_svc.check_key(body.key)
            if body.key in dash_svc.taken_keys(db, ws.id, exclude_id=d.id):
                raise dash_svc.DashboardKeyError(f"Dashboard key '{body.key}' is already used in this workspace")
            d.key = body.key
        if body.domain is not None:
            d.domain = dash_svc.check_domain(body.domain)
    except dash_svc.DashboardKeyError as e:
        raise HTTPException(400, str(e))
    d.name, d.description, d.filters, d.is_template = body.name, body.description, _clean_filters(body.filters), body.is_template
    db.commit()
    return dashboard_out(d)


@router.delete("/dashboards/{did}", status_code=204)
def delete_dashboard(did: int, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    db.delete(_dashboard(db, ws, did))
    db.commit()


@router.post("/dashboards/{did}/widgets", status_code=201)
def add_widget(did: int, body: WidgetIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session), user: str = Depends(current_user)):
    d = _dashboard(db, ws, did)
    _check_chart(body.chart_type)
    spec = body.spec
    if body.report_id:
        r = _report(db, ws, body.report_id)
        spec = QuerySpec.model_validate(r.spec)
    if spec is None:
        raise HTTPException(400, "A widget needs a spec or a report")
    _run(db, ws, spec, user)
    bottom = max([(w.layout or {}).get("y", 0) + (w.layout or {}).get("h", 4) for w in d.widgets] or [0])
    layout = body.layout or {"x": 0, "y": bottom, "w": 3 if body.chart_type == "kpi" else 6, "h": 2 if body.chart_type == "kpi" else 4}
    w = m.DashboardWidget(title=body.title, chart_type=body.chart_type, spec=spec.model_dump(), options=body.options,
                          layout=layout, report_id=body.report_id)
    d.widgets.append(w)
    db.commit()
    return widget_out(w)


@router.put("/dashboards/{did}/widgets/{wid}")
def update_widget(did: int, wid: int, body: WidgetIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session), user: str = Depends(current_user)):
    d = _dashboard(db, ws, did)
    w = next((x for x in d.widgets if x.id == wid), None)
    if not w:
        raise HTTPException(404, "Widget not found")
    _check_chart(body.chart_type)
    if body.spec:
        _run(db, ws, body.spec, user)
        w.spec = body.spec.model_dump()
    w.title, w.chart_type, w.options = body.title, body.chart_type, body.options
    if body.layout:
        w.layout = body.layout
    db.commit()
    return widget_out(w)


@router.delete("/dashboards/{did}/widgets/{wid}", status_code=204)
def delete_widget(did: int, wid: int, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    d = _dashboard(db, ws, did)
    w = next((x for x in d.widgets if x.id == wid), None)
    if not w:
        raise HTTPException(404, "Widget not found")
    d.widgets.remove(w)
    db.commit()


@router.put("/dashboards/{did}/layout")
def save_layout(did: int, items: list[LayoutItem], ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    d = _dashboard(db, ws, did)
    by_id = {w.id: w for w in d.widgets}
    for it in items:
        if it.id in by_id:
            by_id[it.id].layout = {"x": it.x, "y": it.y, "w": it.w, "h": it.h}
    db.commit()
    return dashboard_out(d)


class WidgetRunIn(BaseModel):
    filters: list[dict] = Field(default_factory=list)  # [{field, type, value}] current dashboard filter values
    drill: list[Filter] = Field(default_factory=list)
    drill_dimension: dict | None = None
    compare: str | None = None


apply_dashboard_filters = dash_svc.apply_dashboard_filters  # kept importable from here for older callers


@router.post("/dashboards/{did}/widgets/{wid}/data")
def widget_data(did: int, wid: int, body: WidgetRunIn, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session),
                user: str = Depends(current_user)):
    d = _dashboard(db, ws, did)
    w = next((x for x in d.widgets if x.id == wid), None)
    if not w:
        raise HTTPException(404, "Widget not found")
    spec = apply_dashboard_filters(QuerySpec.model_validate(w.spec), body.filters)
    if body.drill:
        spec.filters = spec.filters + body.drill
    if body.drill_dimension:
        from ..services.spec import Dimension
        spec.dimensions = [Dimension.model_validate(body.drill_dimension)]
        spec.sort, spec.limit = [], None
    if body.compare in ("previous_period", "previous_year"):
        spec.compare = body.compare
    return _run(db, ws, spec, user, source="dashboard") | {"applied_spec": spec.model_dump()}


@router.post("/dashboards/{did}/duplicate", status_code=201)
def duplicate_dashboard(did: int, name: str | None = None, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    """Also used to create a dashboard from a template."""
    src = _dashboard(db, ws, did)
    new_name = name or f"{src.name} (copy)"
    d = m.Dashboard(workspace_id=ws.id, name=new_name, key=dash_svc.new_key(db, ws.id, new_name), domain=src.domain,
                    description=src.description, filters=src.filters, is_template=False)
    for w in src.widgets:
        d.widgets.append(m.DashboardWidget(title=w.title, chart_type=w.chart_type, spec=w.spec, options=w.options,
                                           layout=w.layout, report_id=w.report_id))
    db.add(d)
    db.commit()
    return dashboard_out(d)


@router.get("/dashboards/{did}/values")
def filter_values(did: int, field: str, as_of_field: str | None = None, as_of: str | None = None, newest_first: bool = False,
                  ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session), user: str = Depends(current_user)):
    """Distinct values for a dashboard 'values' or 'as_of' filter. With as_of_field: only the values present on that
    stock day (as_of=YYYY-MM-DD), or on each source's newest day (no as_of), so the dashboard can say which groups have
    no stock record on the day picked."""
    from ..services.spec import Dimension

    _dashboard(db, ws, did)   # the dashboard must exist and be visible to this user
    filters = []
    if as_of_field:
        if as_of and not dash_svc.valid_day(as_of):
            raise HTTPException(400, "as_of must be YYYY-MM-DD")
        filters = [Filter(field=as_of_field, op="eq", value=as_of) if as_of
                   else Filter(field=as_of_field.rsplit(".", 1)[0] + ".is_latest", op="eq", value=True)]
    # newest_first (the stock-day picker): the 500-value cap then drops the OLDEST days, never the newest (review 3 Dec)
    from ..services.spec import SortBy

    spec = (QuerySpec(dimensions=[Dimension(field=field, alias="v")], sort=[SortBy(field="v", dir="desc")], filters=filters, limit=500)
            if newest_first else QuerySpec(dimensions=[Dimension(field=field)], filters=filters, limit=500))
    res = _run(db, ws, spec, user, source="dashboard")
    return [r[0] for r in res["rows"] if r[0] is not None]


# ----------------------------------------------------------------------------------------------- SQL console

class SqlIn(BaseModel):
    sql: str = Field(min_length=1, max_length=20000)


@router.post("/sql")
def run_sql(body: SqlIn, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session), user: str = Depends(current_user)):
    cat = load_catalog(db, ws)
    # 2 Dec 2026 review (Batch C): the row cap goes into the SQL itself (LIMIT cap + 1), so the database stops
    # there instead of sending the whole table to be cut afterwards; one row more than the cap reports truncated.
    from ..config import get_settings

    limit = int(get_settings().query_row_limit)
    try:
        safe = validate_select(body.sql, ws.schema_name, {d.slug for d in cat.datasets.values()}, row_limit=limit)
    except UnsafeSQLError as e:
        log_query(db, ws.id, user, "sql", body.sql, "rejected", str(e))
        raise HTTPException(400, str(e))
    try:
        res = run_readonly(safe, {}, ws.schema_name, row_limit=limit)
    except QueryExecutionError as e:
        log_query(db, ws.id, user, "sql", safe, "error", str(e))
        raise HTTPException(400, str(e))
    log_query(db, ws.id, user, "sql", safe, "ok", duration_ms=res.duration_ms, row_count=res.row_count)
    cols = assistant._infer_columns(res.columns, res.rows)
    return {"columns": cols, "rows": res.rows, "row_count": res.row_count, "truncated": res.truncated,
            "duration_ms": res.duration_ms, "sql": safe, "suggested_chart": suggest_chart(cols, res.rows),
            "insights": insights(cols, res.rows)}


class SavedQueryIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    sql: str = Field(min_length=1, max_length=20000)
    description: str = ""


@router.get("/saved-queries")
def saved_queries(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return [{"id": s.id, "name": s.name, "sql": s.sql, "description": s.description, "created_at": iso(s.created_at)}
            for s in db.query(m.SavedQuery).filter_by(workspace_id=ws.id).order_by(m.SavedQuery.id.desc())]


@router.post("/saved-queries", status_code=201)
def save_query(body: SavedQueryIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    cat = load_catalog(db, ws)
    try:
        validate_select(body.sql, ws.schema_name, {d.slug for d in cat.datasets.values()})
    except UnsafeSQLError as e:
        raise HTTPException(400, str(e))
    s = m.SavedQuery(workspace_id=ws.id, name=body.name, sql=body.sql, description=body.description)
    db.add(s)
    db.commit()
    return {"id": s.id, "name": s.name, "sql": s.sql, "description": s.description, "created_at": iso(s.created_at)}


@router.delete("/saved-queries/{sid}", status_code=204)
def delete_saved_query(sid: int, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    s = db.get(m.SavedQuery, sid)
    if not s or s.workspace_id != ws.id:
        raise HTTPException(404, "Not found")
    db.delete(s)
    db.commit()


# ----------------------------------------------------------------------------------------------- semantic layer

class MetricIn(BaseModel):
    name: str = Field(min_length=1, max_length=63)
    label: str = Field(min_length=1, max_length=200)
    description: str = ""
    kind: str = Field("simple", pattern="^(simple|composite)$")
    dataset_id: int | None = None
    expression: str = Field(min_length=1, max_length=4000)
    filters: list[dict] = Field(default_factory=list)
    time_column: str | None = None
    semi_additive: bool = False
    synonyms: list[str] = Field(default_factory=list)
    format: str = Field("number", pattern="^(number|currency|percent)$")
    higher_is_better: bool = True


def _validate_metric(db, ws, body: MetricIn) -> None:
    if not is_ident(body.name):
        raise HTTPException(400, "Metric name must be lower_snake_case")
    if body.kind == "simple":
        ds = db.get(m.Dataset, body.dataset_id or 0)
        if not ds or ds.workspace_id != ws.id:
            raise HTTPException(400, "Choose the dataset this metric is calculated on")
        cols = {c.name: c for c in ds.columns}
        try:
            validate_expression(body.expression, set(cols), allow_aggregates=True)
        except ExpressionError as e:
            raise HTTPException(400, str(e))
        for f in body.filters:
            if f.get("column") not in cols:
                raise HTTPException(400, f"Filter column '{f.get('column')}' is not in {ds.name}")
        if body.time_column and (body.time_column not in cols or cols[body.time_column].data_type not in ("date", "datetime")):
            raise HTTPException(400, "Time column must be a date column of the dataset")
        if body.semi_additive and not (body.time_column or ds.default_date_column):
            raise HTTPException(400, "Semi-additive metrics need a date column")
    else:
        refs = re.findall(r"\{([a-z_][a-z0-9_]*)\}", body.expression)
        if not refs:
            raise HTTPException(400, "A composite metric combines other metrics, e.g. {returned_units} / NULLIF({units_sold}, 0)")
        existing = {x.name for x in db.query(m.Metric).filter_by(workspace_id=ws.id)}
        missing = [r for r in refs if r not in existing]
        if missing or body.name in refs:
            raise HTTPException(400, f"Unknown metric(s): {', '.join(missing) or body.name}")


@router.get("/metrics")
def list_metrics(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return [metric_out(x) for x in db.query(m.Metric).filter_by(workspace_id=ws.id).order_by(m.Metric.label)]


@router.post("/metrics", status_code=201)
def create_metric(body: MetricIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session), user: str = Depends(current_user)):
    _validate_metric(db, ws, body)
    if db.query(m.Metric).filter_by(workspace_id=ws.id, name=body.name).first():
        raise HTTPException(400, "A metric with this name exists")
    x = m.Metric(workspace_id=ws.id, **body.model_dump())
    if x.kind == "composite":
        x.dataset_id = None
    db.add(x)
    db.flush()
    try:
        run_spec(db, load_catalog(db, ws), QuerySpec(measures=[{"metric": x.name}]), user)
    except (QueryError, QueryExecutionError, UnsafeSQLError) as e:
        db.rollback()
        raise HTTPException(400, f"Metric does not compute: {e}")
    db.commit()
    return metric_out(x)


@router.put("/metrics/{mid}")
def update_metric(mid: int, body: MetricIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session), user: str = Depends(current_user)):
    x = db.get(m.Metric, mid)
    if not x or x.workspace_id != ws.id:
        raise HTTPException(404, "Metric not found")
    _validate_metric(db, ws, body)
    for k, v in body.model_dump().items():
        setattr(x, k, v)
    db.flush()
    try:
        run_spec(db, load_catalog(db, ws), QuerySpec(measures=[{"metric": x.name}]), user)
    except (QueryError, QueryExecutionError, UnsafeSQLError) as e:
        db.rollback()
        raise HTTPException(400, f"Metric does not compute: {e}")
    db.commit()
    return metric_out(x)


@router.delete("/metrics/{mid}", status_code=204)
def delete_metric(mid: int, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    x = db.get(m.Metric, mid)
    if not x or x.workspace_id != ws.id:
        raise HTTPException(404, "Metric not found")
    users = [y.name for y in db.query(m.Metric).filter_by(workspace_id=ws.id, kind="composite") if "{" + x.name + "}" in y.expression]
    if users:
        raise HTTPException(400, f"Used by composite metric(s): {', '.join(users)}")
    db.delete(x)
    db.commit()


class GlossaryIn(BaseModel):
    term: str = Field(min_length=1, max_length=200)
    synonyms: list[str] = Field(default_factory=list)
    target_type: str = Field(pattern="^(column|value|metric)$")
    dataset_id: int | None = None
    column: str | None = None
    value: str | None = None
    metric_name: str | None = None
    description: str = ""


@router.get("/glossary")
def list_glossary(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return [glossary_out(g) for g in db.query(m.GlossaryTerm).filter_by(workspace_id=ws.id).order_by(m.GlossaryTerm.term)]


def _check_glossary(db, ws, body: GlossaryIn):
    if body.target_type == "metric":
        if not db.query(m.Metric).filter_by(workspace_id=ws.id, name=body.metric_name).first():
            raise HTTPException(400, "Unknown metric")
    else:
        ds = db.get(m.Dataset, body.dataset_id or 0)
        if not ds or ds.workspace_id != ws.id or body.column not in {c.name for c in ds.columns}:
            raise HTTPException(400, "Choose a dataset and column")
        if body.target_type == "value" and body.value is None:
            raise HTTPException(400, "Enter the data value this term refers to")


@router.post("/glossary", status_code=201)
def create_glossary(body: GlossaryIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    _check_glossary(db, ws, body)
    g = m.GlossaryTerm(workspace_id=ws.id, **body.model_dump())
    db.add(g)
    db.commit()
    return glossary_out(g)


@router.put("/glossary/{gid}")
def update_glossary(gid: int, body: GlossaryIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    g = db.get(m.GlossaryTerm, gid)
    if not g or g.workspace_id != ws.id:
        raise HTTPException(404, "Not found")
    _check_glossary(db, ws, body)
    for k, v in body.model_dump().items():
        setattr(g, k, v)
    db.commit()
    return glossary_out(g)


@router.delete("/glossary/{gid}", status_code=204)
def delete_glossary(gid: int, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    g = db.get(m.GlossaryTerm, gid)
    if not g or g.workspace_id != ws.id:
        raise HTTPException(404, "Not found")
    db.delete(g)
    db.commit()


class RuleIn(BaseModel):
    dataset_id: int
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    filters: list[dict] = Field(min_length=1)
    enabled: bool = True


def _check_rule(db, ws, body: RuleIn):
    ds = db.get(m.Dataset, body.dataset_id)
    if not ds or ds.workspace_id != ws.id:
        raise HTTPException(400, "Unknown dataset")
    cols = {c.name for c in ds.columns}
    for f in body.filters:
        if f.get("column") not in cols:
            raise HTTPException(400, f"Unknown column {f.get('column')}")


@router.get("/rules")
def list_rules(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return [rule_out(r) for r in db.query(m.BusinessRule).filter_by(workspace_id=ws.id)]


@router.post("/rules", status_code=201)
def create_rule(body: RuleIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    _check_rule(db, ws, body)
    r = m.BusinessRule(workspace_id=ws.id, **body.model_dump())
    db.add(r)
    db.commit()
    return rule_out(r)


@router.put("/rules/{rid}")
def update_rule(rid: int, body: RuleIn, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    r = db.get(m.BusinessRule, rid)
    if not r or r.workspace_id != ws.id:
        raise HTTPException(404, "Not found")
    _check_rule(db, ws, body)
    for k, v in body.model_dump().items():
        setattr(r, k, v)
    db.commit()
    return rule_out(r)


@router.delete("/rules/{rid}", status_code=204)
def delete_rule(rid: int, ws: m.Workspace = Depends(editor), db: Session = Depends(get_session)):
    r = db.get(m.BusinessRule, rid)
    if not r or r.workspace_id != ws.id:
        raise HTTPException(404, "Not found")
    db.delete(r)
    db.commit()


# ----------------------------------------------------------------------------------------------- assistant

class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None
    engine: str = Field("auto", pattern="^(auto|semantic|llm)$")
    domain: str | None = Field(None, pattern="^(stock|operations|executive)$")   # Phase 7: a domain assistant


def _ask_scope(db, ws, body: "AskIn"):
    """Phase 7: `domain` (from the Alerts page) asks a domain assistant (admins, scheduled agents and the agent loop on);
    otherwise the global assistant or the Phase 0 path."""
    from ..config import get_settings
    from ..services.nlq import claude

    s = get_settings()
    if body.domain and s.assistant_scheduled and s.assistant_agent_loop and claude.enabled() and body.engine != "semantic" \
            and permissions.acting(ws)[1] == "admin":
        from ..services.agent import domain_scope

        return domain_scope.scope(db, ws, load_catalog(db, ws), body.domain)
    return _global_scope(db, ws, body.engine)


def _global_scope(db, ws, engine: str):
    """Phase 6: with ASSISTANT_GLOBAL (and the agent loop) on, workspace admins get the global assistant on the Ask page;
    everyone else, and the "Semantic engine" choice, keep the Phase 0 path."""
    from ..config import get_settings
    from ..services.nlq import claude

    s = get_settings()
    if not (s.assistant_global and s.assistant_agent_loop and claude.enabled()) or engine == "semantic":
        return None
    if permissions.acting(ws)[1] != "admin":
        return None
    from ..services.agent import global_scope

    return global_scope.scope(db, ws, load_catalog(db, ws))


@router.post("/assistant/ask")
def ask(body: AskIn, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session), user: str = Depends(current_user)):
    scope = _ask_scope(db, ws, body)
    rate_limit.check(db, user, ws.id, body.engine)
    audit.record(user, "assistant_ask", ws.id, scope.scope_type if scope else "ask", {"conversation_id": body.conversation_id, "engine": body.engine})
    return assistant.answer(db, ws, user, body.question, body.conversation_id, engine=body.engine, scope=scope)


@router.post("/assistant/ask/stream")
def ask_stream(body: AskIn, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session), user: str = Depends(current_user)):
    """The Ask page as server-sent events (same events as the dashboard chat's stream)."""
    scope = _ask_scope(db, ws, body)
    rate_limit.check(db, user, ws.id, body.engine)
    audit.record(user, "assistant_ask", ws.id, scope.scope_type if scope else "ask", {"conversation_id": body.conversation_id, "stream": True, "engine": body.engine})
    return _stream_answer(ws, user, body, scope)


@router.get("/assistant/suggestions")
def ask_suggestions(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    from ..services.nlq.parser import suggest_questions
    return suggest_questions(load_catalog(db, ws))


@router.get("/conversations")
def conversations(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session), user: str = Depends(current_user)):
    """The Ask page's threads (from before the global assistant, with it, and with the domain assistants)."""
    return [{"id": c.id, "title": c.title, "created_at": iso(c.created_at), "updated_at": iso(c.updated_at),
             "message_count": len(c.messages), "scope_type": c.scope_type}
            for c in db.query(m.Conversation).filter(m.Conversation.workspace_id == ws.id, m.Conversation.user_email == user,
                                                     m.Conversation.scope_type.in_(("workspace", "global"))
                                                     | m.Conversation.scope_type.like("domain:%"),   # Phase 7
                                                     m.Conversation.archived.is_(False))
            .order_by(m.Conversation.updated_at.desc()).limit(100)]


@router.get("/conversations/{cid}")
def conversation(cid: int, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session), user: str = Depends(current_user)):
    c = db.get(m.Conversation, cid)
    if not c or c.workspace_id != ws.id or c.user_email != user:
        raise HTTPException(404, "Conversation not found")
    return {"id": c.id, "title": c.title, "scope_type": c.scope_type, "dashboard_key": c.dashboard_key,
            "messages": [{"id": x.id, "role": x.role, "content": x.content, "payload": x.payload, "feedback": x.feedback,
                          "created_at": iso(x.created_at)} for x in c.messages]}


class FeedbackIn(BaseModel):
    feedback: str | None = Field(default=None, pattern="^(up|down)$")
    note: str = Field(default="", max_length=2000)


@router.post("/conversations/{cid}/messages/{mid}/feedback")
def message_feedback(cid: int, mid: int, body: FeedbackIn, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session),
                     user: str = Depends(current_user)):
    """Thumbs up / down on an assistant answer (null clears it). Only the thread's owner can rate it."""
    c = db.get(m.Conversation, cid)
    if not c or c.workspace_id != ws.id or c.user_email != user:
        raise HTTPException(404, "Conversation not found")
    msg = next((x for x in c.messages if x.id == mid and x.role == "assistant"), None)
    if not msg:
        raise HTTPException(404, "Answer not found")
    msg.feedback, msg.feedback_note = body.feedback, body.note
    db.commit()
    return {"id": msg.id, "feedback": msg.feedback, "note": msg.feedback_note}


# ----------------------------------------------------------------------------------------------- dashboard assistant

class DashboardAskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: int | None = None
    engine: str = Field("auto", pattern="^(auto|semantic|llm)$")
    screen_state: dict = Field(default_factory=dict)


def _dashboard_chat_on():
    from ..config import get_settings

    if not get_settings().assistant_dashboard_chat:
        raise HTTPException(403, "The dashboard assistant is switched off (ASSISTANT_DASHBOARD_CHAT)")


def _dashboard_by_key(db, ws, key) -> m.Dashboard:
    d = db.query(m.Dashboard).filter_by(workspace_id=ws.id, key=key).one_or_none()
    if not d or not permissions.can_see_dashboard(db, ws, d):
        raise HTTPException(404, "Dashboard not found")
    return d


# Until real sign-in exists (Phase 3 of docs/AI_ASSISTANTS_PLAN.md), only workspace admins can use the dashboard chat.
@router.post("/dashboards/key/{key}/assistant/ask")
def dashboard_ask(key: str, body: DashboardAskIn, ws: m.Workspace = Depends(admin), db: Session = Depends(get_session),
                  user: str = Depends(current_user)):
    _dashboard_chat_on()
    scope = _dashboard_scope(db, ws, key, body.screen_state, user)
    rate_limit.check(db, user, ws.id, body.engine)
    audit.record(user, "assistant_ask", ws.id, f"dashboard:{key}", {"conversation_id": body.conversation_id, "engine": body.engine})
    return assistant.answer(db, ws, user, body.question, body.conversation_id, engine=body.engine, scope=scope)


def _dashboard_scope(db, ws, key: str, screen_state: dict, user: str):
    from ..services.agent import context as actx

    d = _dashboard_by_key(db, ws, key)
    try:
        screen = actx.validate_screen(d, screen_state)
    except actx.ScreenStateError as e:
        raise HTTPException(400, str(e))
    cat = load_catalog(db, ws)
    return assistant.AnswerScope(scope_type="dashboard", dashboard_key=d.key,
                                 prompt=actx.DASHBOARD_PROMPT + "\n\n" + actx.build_dashboard_pack(db, d, cat),
                                 screen_text=actx.screen_summary(db, d, cat, screen, user), screen=screen,
                                 screen_json=screen.as_json())


@router.post("/dashboards/key/{key}/assistant/ask/stream")
def dashboard_ask_stream(key: str, body: DashboardAskIn, ws: m.Workspace = Depends(admin), db: Session = Depends(get_session),
                         user: str = Depends(current_user)):
    """Same as /ask, as server-sent events: one `step` / `step_done` event per tool call while the answer is worked
    out, then `answer` (the full payload) or `error`. Lets the chat show progress on multi-step answers."""
    _dashboard_chat_on()
    scope = _dashboard_scope(db, ws, key, body.screen_state, user)   # validation errors are plain 400s, before streaming
    rate_limit.check(db, user, ws.id, body.engine)
    audit.record(user, "assistant_ask", ws.id, f"dashboard:{key}", {"conversation_id": body.conversation_id, "stream": True, "engine": body.engine})
    return _stream_answer(ws, user, body, scope)


def _stream_answer(ws: m.Workspace, user: str, body, scope):
    """Answer in a thread with its own database session and stream its progress as server-sent events: one `step` /
    `step_done` event per tool call, then `answer` (the full payload) or `error`."""
    import json as _json
    import queue
    import threading

    from fastapi.responses import StreamingResponse

    from ..db import SessionLocal

    ws_id, acting_role = ws.id, permissions.acting(ws)[1]
    events: queue.Queue = queue.Queue()

    def work():
        own = SessionLocal()   # the request's session closes when the handler returns; the stream outlives it
        try:
            # the thread's own copy of the workspace must carry who is asking, or the assistant would see everything
            own_ws = permissions.set_acting(own.get(m.Workspace, ws_id), user, acting_role)
            out = assistant.answer(own, own_ws, user, body.question, body.conversation_id,
                                   engine=body.engine, scope=scope, on_event=events.put)
            events.put({"type": "answer", "answer": out})
        except Exception as e:  # noqa: BLE001
            events.put({"type": "error", "detail": str(e).splitlines()[0][:300] if str(e) else "Failed"})
        finally:
            own.close()
            events.put(None)

    threading.Thread(target=work, daemon=True).start()

    def stream():
        yield ": started\n\n"
        while True:
            try:
                e = events.get(timeout=15)
            except queue.Empty:
                yield ": keep-alive\n\n"
                continue
            if e is None:
                return
            yield f"event: {e['type']}\ndata: {_json.dumps(e, default=str, ensure_ascii=False)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/dashboards/key/{key}/assistant/conversations")
def dashboard_conversations(key: str, ws: m.Workspace = Depends(admin), db: Session = Depends(get_session),
                            user: str = Depends(current_user)):
    _dashboard_chat_on()
    d = _dashboard_by_key(db, ws, key)
    return [{"id": c.id, "title": c.title, "created_at": iso(c.created_at), "updated_at": iso(c.updated_at),
             "message_count": len(c.messages)}
            for c in db.query(m.Conversation).filter_by(workspace_id=ws.id, user_email=user, scope_type="dashboard",
                                                        dashboard_key=d.key, archived=False)
            .order_by(m.Conversation.updated_at.desc()).limit(50)]


@router.delete("/conversations/{cid}", status_code=204)
def delete_conversation(cid: int, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session), user: str = Depends(current_user)):
    c = db.get(m.Conversation, cid)
    if not c or c.workspace_id != ws.id or c.user_email != user:
        raise HTTPException(404, "Conversation not found")
    # its queued background work (summary, memory extraction) goes with it
    db.query(m.Job).filter(m.Job.status == "queued",
                           m.Job.dedupe_key.in_((f"summary:{c.id}", f"extract:{c.id}"))).delete(synchronize_session=False)
    db.delete(c)
    db.commit()
