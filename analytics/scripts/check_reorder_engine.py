"""Parity check on the live data: the single-SKU dashboard's engine (reorder_engine.py) at the default settings must give the
same figures as reorder_calc.py (the Stock availability page) for every SKU of the workspace. Read-only.

    cd analytics/backend
    .venv/Scripts/python ../scripts/check_reorder_engine.py [--ws 34]
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

from app import models as m  # noqa: E402
from app.db import SessionLocal, get_engine  # noqa: E402
from app.services import reorder as svc, reorder_engine as en, reorder_sku as sku_svc  # noqa: E402
from app.services.catalog import load_catalog  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", type=int, default=34)
    a = ap.parse_args()
    with SessionLocal(bind=get_engine()) as db:
        ws = db.get(m.Workspace, a.ws)
        cat = load_catalog(db, ws)
        if not svc.available(cat):
            print("the reorder datasets are not imported in this workspace")
            return 2
        saved = svc.get_settings(db, ws.id)
        inputs, sales, as_of, data_start = svc.load(cat)
        P = en.Data.from_sales(sales)
        bad = ties = 0
        for row in inputs:
            errs = sku_svc.parity_differences(row, sales.get(row["sku_code"], {}), as_of, data_start, saved, P)
            real = sku_svc.real_differences(errs)
            ties += len(errs) > len(real)
            if errs and (real or bad + ties <= 20):
                print(row["sku_code"], "; ".join(errs))
            bad += bool(real)
        print(f"{len(inputs)} SKUs checked (as of {as_of}), {bad} differ from reorder_calc.py"
              + (f", {ties} only by a float tie on a threshold" if ties else ""))
        return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
