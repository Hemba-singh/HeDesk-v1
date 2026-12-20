"""Static guards for Hospital Phase 1 (no DB/env needed)."""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
def test_hospital_plan_pricing():
    core = (ROOT / "core.py").read_text()
    assert '"hospital": {"name": "Hospital", "amount": 1399.0' in core
    assert '"hospital_annual": {"name": "Hospital Annual", "amount": 13990.0' in core
    assert '"hospital": True' in core
def test_hospital_routes_registered():
    server = (ROOT / "server.py").read_text()
    routes = (ROOT / "routes" / "hospital.py").read_text()
    assert "hospital," in server
    for path in ["/hospital/bed-board", "/hospital/admissions", "/discharge", "/bill", "/hospital/nursing/notes", "/hospital/ot/bookings", "/hospital/lab/orders", "/hospital/insurance/claims"]:
        assert path in routes
