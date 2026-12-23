"""Pharmacy branch stock + OTC sale + loose quantity (2026-12-23).

Static checks (no server/Mongo in this environment) plus pure-logic checks
of the pack conversion extracted from the route module.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
P = (ROOT / "backend/routes/pharmacy.py").read_text()
S = (ROOT / "backend/server.py").read_text()
FE = ROOT / "frontend/src"


def test_loose_conversion_logic():
    # Extract _pack_size/_to_pack_qty and run them with a stub HTTPException
    src = P[P.index("def _pack_size"):P.index("async def _resolve_branch")]
    ns = {}

    class HTTPException(Exception):
        def __init__(self, status_code, detail):
            self.status_code, self.detail = status_code, detail

    ns["HTTPException"] = HTTPException
    exec(src, ns)
    med = {"name": "Dolo 650", "unit": "strip", "pack_size": 10}
    assert ns["_to_pack_qty"](med, 6, "loose") == 0.6      # 6 tablets of strip-10
    assert ns["_to_pack_qty"](med, 2, "pack") == 2
    assert ns["_pack_size"]({}) == 1                        # legacy medicine, no migration
    try:
        ns["_to_pack_qty"]({"name": "Syrup", "unit": "bottle"}, 5, "loose")
        raise AssertionError("loose sale without pack_size must be refused")
    except HTTPException as e:
        assert e.status_code == 400


def test_branch_stock_wiring():
    # FEFO and stock map are branch-scoped; legacy rows = default branch
    assert "_allocate_fefo(clinic_id, med_id, qty, branch_id)" in P
    assert "branch_filter_query" in P
    assert '"branch_id": branch_id' in P                    # batches/purchases stamped
    assert '"/pharmacy/stock/transfer"' in P
    assert "transfer_out" in P and "transfer_in" in P
    # atomic conditional deduction kept for transfer + allocation
    assert '"qty_available": {"$gte": qty}' in P
    assert '"qty_available": {"$gte": take}' in P


def test_otc_sale_guards():
    assert '"/pharmacy/otc-sales"' in P
    assert "pharmacy_otc_sales" in P and "pharmacy_otc_sales" in S
    # Schedule H/H1/X + rx_required refused at counter
    assert '("H", "H1", "X")' in P and "rx_required" in P
    # rollback on any short line, idempotency, invoice with payment
    assert "_rollback(clinic_id, all_allocations)" in P
    assert "idempotency_key" in P
    assert '"source": "pharmacy_otc"' in P
    assert "otc_out" in P


def test_backward_compatible_defaults():
    # New medicine fields default to legacy behaviour
    assert "pack_size: float = Field(default=1, gt=0)" in P
    assert 'quantity_unit: Literal["pack", "loose"] = "pack"' in P
    assert "branch_id: Optional[str] = None" in P


def test_frontend_counter_sale():
    otc = (FE / "components/pharmacy/OtcSaleTab.jsx").read_text()
    page = (FE / "pages/Pharmacy.jsx").read_text()
    form = (FE / "components/pharmacy/MedicineFormDialog.jsx").read_text()
    assert "/pharmacy/otc-sales" in otc and "quantity_unit" in otc
    assert "OtcSaleTab" in page and "pharmacy-branch-select" in page
    assert "pack_size" in form and "schedule" in form
    # branch threaded into existing tabs
    for f in ("DispensingTab.jsx", "InventoryTab.jsx", "PurchasesTab.jsx", "ReportsTab.jsx"):
        assert "branchId" in (FE / "components/pharmacy" / f).read_text(), f


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
