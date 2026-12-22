"""Static regression tests: clinic nav separation + dashboard loading.

Run directly: python3 backend/tests/test_clinic_nav_dashboard.py
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def read(p):
    return (ROOT / p).read_text()


def test_no_hospital_tab_in_clinic_nav():
    s = read("frontend/src/components/AppLayout.jsx")
    clinic_nav = s.split("const ALL_NAV")[1].split("];")[0]
    assert '"/hospital"' not in clinic_nav
    assert 'label: "Hospital"' not in clinic_nav
    # Hospital platform nav itself is untouched.
    assert "HOSPITAL_NAV" in s and "/hospital?tab=patient" in s


def test_patient_tab_directly_under_dashboard():
    s = read("frontend/src/components/AppLayout.jsx")
    clinic_nav = s.split("const ALL_NAV")[1].split("];")[0]
    labels = [line.split('label: "')[1].split('"')[0]
              for line in clinic_nav.splitlines() if 'label: "' in line]
    assert labels[:2] == ["Dashboard", "Patients"], labels
    hospital_nav = s.split("const HOSPITAL_NAV")[1].split("];")[0]
    h_labels = [line.split('label: "')[1].split('"')[0]
                for line in hospital_nav.splitlines() if 'label: "' in line]
    assert h_labels[:2] == ["Dashboard", "Patient"], h_labels


def test_dashboard_never_spins_forever():
    s = read("frontend/src/pages/Dashboard.jsx")
    assert "if (loading || !data)" not in s
    assert "dashboard-error" in s and "dashboard-retry-btn" in s
    assert "ECONNABORTED" in s


def test_api_has_timeout():
    s = read("frontend/src/lib/api.js")
    assert s.count("timeout: 20000") >= 2


def test_route_separation():
    s = read("frontend/src/App.js")
    assert "hospitalOk" in s
    assert 'user.account_type !== "hospital" && hospitalAllow' in s
    assert 'window.location.hash = "#/billing/upgrade"' not in s


def test_dashboard_summary_ist_and_parallel():
    s = read("backend/routes/admin.py")
    assert "timedelta(hours=5, minutes=30)" in s
    assert "asyncio.gather" in s.split("dashboard_summary")[1]





def test_no_infinite_spinner_gates():
    for p in [
        "frontend/src/components/pharmacy/ReportsTab.jsx",
        "frontend/src/pages/PatientDetail.jsx",
    ]:
        s = read(p)
        assert "loading || !summary" not in s
        assert "loading || !data" not in s


def test_error_boundary_wired():
    assert "ErrorBoundary" in read("frontend/src/App.js")
    assert "getDerivedStateFromError" in read(
        "frontend/src/components/ErrorBoundary.jsx")


def test_no_infinite_spinner_gates():
    for p in [
        "frontend/src/components/pharmacy/ReportsTab.jsx",
        "frontend/src/pages/PatientDetail.jsx",
    ]:
        s = read(p)
        assert "loading || !summary" not in s
        assert "loading || !data" not in s


def test_error_boundary_wired():
    assert "ErrorBoundary" in read("frontend/src/App.js")
    assert "getDerivedStateFromError" in read(
        "frontend/src/components/ErrorBoundary.jsx")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all pass")