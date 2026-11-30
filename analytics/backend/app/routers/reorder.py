"""Stock availability / reorder page for the Bagru warehouse. Everyone with access to the workspace can read it; only workspace
admins can change the settings."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from .. import models as m
from ..db import get_session
from ..deps import admin, current_user, viewer
from ..services import audit, reorder as svc, reorder_sku as sku_svc
from ..services.catalog import load_catalog

router = APIRouter(prefix="/api/workspaces/{ws_id}/reorder", tags=["reorder"])


def _cat(db: Session, ws: m.Workspace):
    cat = load_catalog(db, ws)
    if not svc.available(cat):
        raise HTTPException(409, "The reorder datasets are not imported in this workspace yet "
                                 "(run scripts/configure_warehouse_workspace.py)")
    return cat


@router.get("")
def reorder_table(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return svc.table(_cat(db, ws), db, ws.id)


@router.get("/data-quality")
def reorder_data_quality(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return svc.data_quality(_cat(db, ws))


@router.get("/settings")
def reorder_settings(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return svc.get_settings(db, ws.id).as_dict()


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    buffer_days: int | None = None
    extra_moq_share: float | None = None
    k_a: float | None = None
    k_b: float | None = None
    k_c: float | None = None
    cover_months: int | None = None
    growth_min: float | None = None
    growth_max: float | None = None


@router.put("/settings")
def save_reorder_settings(body: SettingsIn, ws: m.Workspace = Depends(admin), db: Session = Depends(get_session),
                          user: str = Depends(current_user)):
    values = {**svc.get_settings(db, ws.id).as_dict(), **body.model_dump(exclude_none=True)}
    values.pop("review_cycle", None)
    try:
        s = svc.save_settings(db, ws.id, user, values)
    except svc.ReorderInputError as e:
        raise HTTPException(422, str(e)) from e
    audit.record(user, "reorder_settings", ws.id, "reorder", s.as_dict())
    return s.as_dict()


@router.get("/export.csv")
def reorder_export(ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    return Response(svc.export_csv(_cat(db, ws), db, ws.id), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="reorder-list.csv"'})


class SkuViewIn(BaseModel):
    """Settings and what-if values of the single-SKU dashboard; they change only the view, nothing is saved."""
    model_config = ConfigDict(extra="forbid")
    settings: dict[str, float | int | str | None] = {}
    overrides: dict[str, float | int | str | None] = {}


@router.post("/sku-index")
def reorder_sku_index(body: SkuViewIn, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    try:
        return sku_svc.index(_cat(db, ws), db, ws.id, body.settings)
    except svc.ReorderInputError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/sku-view/{sku_code}")
def reorder_sku_view(sku_code: str, body: SkuViewIn, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    try:
        return sku_svc.view(_cat(db, ws), db, ws.id, sku_code, body.settings, body.overrides)
    except svc.ReorderInputError as e:
        raise HTTPException(422, str(e)) from e
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/{sku_code}")
def reorder_detail(sku_code: str, ws: m.Workspace = Depends(viewer), db: Session = Depends(get_session)):
    try:
        return svc.detail(_cat(db, ws), db, ws.id, sku_code)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
