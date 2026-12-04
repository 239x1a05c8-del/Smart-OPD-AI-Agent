import pytest
from datetime import datetime
import database
from token_manager import allocate_token, update_token_status


def setup_data(monkeypatch, tmp_path):
    db_file = tmp_path / "tokens.db"
    monkeypatch.setattr(database, "DB_PATH", db_file)
    database.initialize_database()
    conn = database.get_connection()
    conn.execute("""
        INSERT INTO patients(patient_id,name,age,gender,phone,preferred_language,
        chief_complaint,reported_symptoms,triage_status,recommended_department,registered_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)
    """, ("PID-TEST", "Test Patient", 30, "Other", "1234567890",
          "English", "cough", "cough", "ROUTINE", "General Medicine",
          datetime.now().isoformat()))
    conn.commit()
    conn.close()


def insert_patient(patient_id, status="ROUTINE", department="General Medicine"):
    conn = database.get_connection()
    conn.execute(
        """
        INSERT INTO patients(
            patient_id,name,age,gender,preferred_language,chief_complaint,
            reported_symptoms,triage_status,recommended_department,registered_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?)
        """,
        (
            patient_id, "Another Patient", 35, "Other", "English", "cough",
            "cough", status, department, datetime.now().isoformat(),
        ),
    )
    conn.commit()
    conn.close()


def test_unavailable_doctor_rejected(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="unavailable"):
        allocate_token("PID-TEST", "D009", "General Medicine", "ROUTINE")


def test_capacity_reached_rejected(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    insert_patient("PID-CAPACITY")
    conn = database.get_connection()
    conn.execute("UPDATE doctors SET max_daily_tokens=1 WHERE doctor_id='D001'")
    conn.commit()
    conn.close()
    allocate_token("PID-CAPACITY", "D001", "General Medicine", "ROUTINE")
    with pytest.raises(ValueError, match="capacity"):
        allocate_token("PID-TEST", "D001", "General Medicine", "ROUTINE")


def test_duplicate_prevention(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    first = allocate_token("PID-TEST", "D001", "General Medicine", "ROUTINE")
    with pytest.raises(ValueError, match="already has an active token"):
        allocate_token("PID-TEST", "D001", "General Medicine", "ROUTINE")
    insert_patient("PID-SECOND")
    second = allocate_token("PID-SECOND", "D001", "General Medicine", "ROUTINE")
    conn = database.get_connection()
    second_count = conn.execute("SELECT COUNT(*) FROM tokens").fetchone()[0]
    conn.close()
    assert first["token_number"].startswith("OPD-")
    assert first["token_number"] != second["token_number"]
    assert second_count == 2


def test_emergency_no_token(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    conn = database.get_connection()
    conn.execute(
        "UPDATE patients SET triage_status='EMERGENCY',recommended_department='Emergency Department' WHERE patient_id='PID-TEST'"
    )
    conn.commit()
    conn.close()
    with pytest.raises(ValueError, match="Ordinary"):
        allocate_token("PID-TEST", "D010", "Emergency Department", "EMERGENCY")


def test_urgent_cannot_bypass_service_guard(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="only be allocated for routine"):
        allocate_token("PID-TEST", "D001", "General Medicine", "URGENT")


def test_stored_nonroutine_status_cannot_be_overridden(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    conn = database.get_connection()
    conn.execute("UPDATE patients SET triage_status='EMERGENCY' WHERE patient_id='PID-TEST'")
    conn.commit()
    conn.close()
    with pytest.raises(ValueError, match="recorded as ROUTINE"):
        allocate_token("PID-TEST", "D001", "General Medicine", "ROUTINE")


def test_unknown_patient_rejected(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="Patient could not be found"):
        allocate_token("PID-MISSING", "D001", "General Medicine", "ROUTINE")


def test_prior_day_token_does_not_block_a_new_visit(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    conn = database.get_connection()
    conn.execute(
        """
        INSERT INTO tokens(
            token_number,patient_id,doctor_id,department,status,
            allocation_date,allocation_time,consultation_room
        ) VALUES(?,?,?,?,?,?,?,?)
        """,
        (
            "OPD-20200101-001", "PID-TEST", "D001", "General Medicine",
            "Completed", "2020-01-01", "09:00:00", "GM-101",
        ),
    )
    conn.commit()
    conn.close()
    today_token = allocate_token("PID-TEST", "D001", "General Medicine", "ROUTINE")
    assert today_token["token_number"].endswith("-001")


def test_wrong_department_doctor_rejected(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="does not belong"):
        allocate_token("PID-TEST", "D003", "General Medicine", "ROUTINE")


def test_token_has_room_and_skips_cancelled_token_number(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    first = allocate_token("PID-TEST", "D001", "General Medicine", "ROUTINE")
    from token_manager import update_token_status
    update_token_status(first["token_number"], "Cancelled")
    next_token = allocate_token("PID-TEST", "D001", "General Medicine", "ROUTINE")

    assert first["consultation_room"] == "GM-101"
    assert next_token["consultation_room"] == "GM-101"
    assert next_token["token_number"].endswith("-002")


def test_status_transitions_and_cancellation_capacity(tmp_path, monkeypatch):
    setup_data(monkeypatch, tmp_path)
    conn = database.get_connection()
    conn.execute("UPDATE doctors SET max_daily_tokens=1 WHERE doctor_id='D001'")
    conn.commit()
    conn.close()
    first = allocate_token("PID-TEST", "D001", "General Medicine", "ROUTINE")
    update_token_status(first["token_number"], "In Consultation")
    update_token_status(first["token_number"], "Cancelled")
    with pytest.raises(ValueError, match="cannot transition"):
        update_token_status(first["token_number"], "Waiting")
    conn = database.get_connection()
    allocated = conn.execute(
        "SELECT allocated_tokens FROM doctors WHERE doctor_id='D001'"
    ).fetchone()[0]
    conn.close()
    assert allocated == 0

    insert_patient("PID-SECOND")
    next_token = allocate_token("PID-SECOND", "D001", "General Medicine", "ROUTINE")
    update_token_status(next_token["token_number"], "Completed")
    with pytest.raises(ValueError, match="cannot transition"):
        update_token_status(next_token["token_number"], "In Consultation")
