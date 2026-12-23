"""Pharmacy bulk stock import (2026-12-23).

Pure-logic checks of the row validator / dedupe / file parser extracted from
the route module, plus static wiring checks. No server/Mongo here.
"""
import io
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
P = (ROOT / "backend/routes/pharmacy.py").read_text()
S = (ROOT / "backend/server.py").read_text()
FE = ROOT / "frontend/src"


def _load_import_logic():
    src = P[P.index("IMPORT_COLUMNS = ["):P.index("async def _import_plan")]
    ns = {}
    header = (
        "import csv, io, re, calendar\n"
        "from datetime import datetime, date\n"
        "from typing import List\n"
        "MEDICINE_FORMS = ['tablet','capsule','syrup','injection','ointment','drops','sachet','other']\n"
        "class HTTPException(Exception):\n"
        "    def __init__(self, status_code, detail):\n"
        "        self.status_code, self.detail = status_code, detail\n"
    )
    exec(header + src, ns)
    return ns


def test_validate_row_pack_and_loose():
    ns = _load_import_logic()
    ok = ns["_validate_import_row"]({
        "medicine_name": "Dolo 650", "strength": "650 mg", "form": "tablet",
        "unit": "strip", "pack_size": "10", "batch_number": "DL1",
        "expiry_date": "2027-06-30", "quantity": "100", "quantity_unit": "pack",
        "cost_price": "22", "mrp": "30", "gst_pct": "12",
    }, 0, "2026-12-23")
    assert ok["errors"] == [] and ok["pack_qty"] == 100 and ok["row"] == 2

    loose = ns["_validate_import_row"]({
        "name": "Dolo 650", "batch": "DL2", "expiry": "06/2027",
        "qty": "60", "qty_unit": "loose", "pack_size": 10, "mrp": 30,
    }, 1, "2026-12-23")
    assert loose["errors"] == []
    assert loose["pack_qty"] == 6            # 60 loose tablets = 6 strips of 10
    assert loose["expiry_date"] == "2027-06-30"   # MM/YYYY → month end

    bad = ns["_validate_import_row"]({
        "medicine_name": "Old Syrup", "form": "syrup", "batch_number": "X1",
        "expiry_date": "2020-01-01", "quantity": "5", "quantity_unit": "loose",
        "mrp": "0", "schedule": "Schedule Q", "gst_pct": "40",
    }, 2, "2026-12-23")
    joined = " ".join(bad["errors"])
    assert "in the past" in joined and "pack_size" in joined
    assert "schedule" in joined and "gst_pct" in joined and "mrp" in joined


def test_schedule_h_forces_rx_required():
    ns = _load_import_logic()
    r = ns["_validate_import_row"]({
        "medicine_name": "Amoxicillin", "batch_number": "A1",
        "expiry_date": "31/03/2027", "quantity": 50, "mrp": 110, "schedule": "Schedule H",
    }, 0, "2026-12-23")
    assert r["errors"] == [] and r["schedule"] == "H" and r["rx_required"] is True
    assert r["expiry_date"] == "2027-03-31"


def test_dedupe_merges_and_flags_conflicts():
    ns = _load_import_logic()
    base = {"medicine_name": "Dolo", "strength": "650 mg", "batch_number": "B1",
            "expiry_date": "2027-06-30", "quantity": 10, "quantity_unit": "pack",
            "mrp": 30, "cost_price": 22}
    rows = [ns["_validate_import_row"](dict(base), i, "2026-12-23") for i in range(2)]
    kept = ns["_dedupe_import_rows"](rows)
    assert len(kept) == 1 and kept[0]["pack_qty"] == 20
    assert kept[0]["merged_rows"] == [3]

    conflict = [ns["_validate_import_row"](dict(base), 0, "2026-12-23"),
                ns["_validate_import_row"]({**base, "mrp": 35}, 1, "2026-12-23")]
    kept = ns["_dedupe_import_rows"](conflict)
    assert len(kept) == 2 and "Duplicate of row 2" in kept[1]["errors"][0]


def test_parse_csv_and_xlsx():
    ns = _load_import_logic()
    csv_bytes = (b"medicine_name,batch_number,expiry_date,quantity,mrp\n"
                 b"Dolo 650,DL1,2027-06-30,100,30\n\n")
    rows = ns["_parse_import_file"]("stock.csv", csv_bytes)
    assert len(rows) == 1 and rows[0]["medicine_name"] == "Dolo 650"

    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active
    ws.append(ns["IMPORT_COLUMNS"])
    ws.append(ns["IMPORT_EXAMPLES"][0])
    buf = io.BytesIO(); wb.save(buf)
    rows = ns["_parse_import_file"]("stock.xlsx", buf.getvalue())
    assert len(rows) == 1 and rows[0]["medicine_name"] == "Dolo 650"
    v = ns["_validate_import_row"](rows[0], 0, "2026-12-23")
    assert v["errors"] == [] and v["pack_qty"] == 100


def test_import_wiring_and_guards():
    assert '"/pharmacy/stock/import/template"' in P
    assert '"/pharmacy/stock/import/preview"' in P
    assert '"/pharmacy/stock/import"' in P
    # branch-scoped, ledger written, duplicate-file guard, atomic rollback
    assert "pharmacy_stock_imports" in P and "pharmacy_stock_imports" in S
    assert "file_hash" in P and "status\": \"completed\"" in P
    assert 'ref_type="bulk_import"' in P
    assert "_rollback_import" in P and 'mode == "atomic"' in P
    assert "IMPORT_MAX_ROWS = 5000" in P
    # openpyxl declared so Emergent installs it
    assert "openpyxl" in (ROOT / "backend/requirements.txt").read_text()


def test_frontend_bulk_import():
    dlg = (FE / "components/pharmacy/BulkImportDialog.jsx").read_text()
    inv = (FE / "components/pharmacy/InventoryTab.jsx").read_text()
    assert "/pharmacy/stock/import/preview" in dlg
    assert "/pharmacy/stock/import/template" in dlg
    assert "import-mode-atomic" in dlg and "import-force" in dlg
    assert "BulkImportDialog" in inv and "bulk-import-btn" in inv
    assert "branchId={branchId}" in inv


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
