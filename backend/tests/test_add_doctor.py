"""Add doctor: profile fields, timings->schedule, plan lock UI (static)."""
import pathlib
ROOT=pathlib.Path(__file__).resolve().parents[2]
CORE=(ROOT/"backend/core.py").read_text()
CLINIC=(ROOT/"backend/routes/clinic.py").read_text()
TEAM=(ROOT/"frontend/src/pages/Team.jsx").read_text()
def test_doctor_fields_in_models():
    for f in ("phone","consultation_fee","consultation_days","consultation_start","consultation_end","slot_duration_minutes"):
        assert CORE.count(f)>=2, f  # create + update
def test_create_syncs_schedule_and_seat_gate():
    assert "_doctor_profile_fields" in CLINIC and "_sync_doctor_schedule" in CLINIC
    assert "doctor_schedules.update_one" in CLINIC
    assert "_assert_doctor_seat_available" in CLINIC  # Basic 1 / Pro unlimited
    assert "Consultation end time must be after start" in CLINIC
def test_update_new_role_defined_before_use():
    assert CLINIC.index("new_role = updates.get") < CLINIC.index("if new_role is not None and new_role != target")
def test_ui_add_doctor():
    for t in ("add-doctor-btn","add-doctor-locked-btn","doctor-fields","doctor-phone-input","doctor-fee-input","doctor-reg-input","Consultation days"):
        assert t in TEAM, t
    assert "appointments, queue" in TEAM
def test_microsite_doctors_fee_timings():
    ms=(ROOT/"backend/routes/microsite.py").read_text()
    assert '"consultation_fee": 1, "timings": 1' in ms
    ui=(ROOT/"frontend/src/pages/microsite/MicrositeDoctors.jsx").read_text()
    assert "d.timings" in ui and "d.consultation_fee" in ui
