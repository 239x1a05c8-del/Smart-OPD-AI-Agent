import database
import pytest
from doctor_database import get_available_doctors, get_doctors, set_availability


def test_database_initializes(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setattr(database, "DB_PATH", db_file)
    database.initialize_database()
    conn = database.get_connection()
    doctors = conn.execute("SELECT COUNT(*) FROM doctors").fetchone()[0]
    assert doctors >= 10
    conn.close()


def test_patient_records_persist_across_database_reinitialization(tmp_path, monkeypatch):
    db_file = tmp_path / "persistent.db"
    monkeypatch.setattr(database, "DB_PATH", db_file)
    database.initialize_database()
    database.execute(
        """
        INSERT INTO patients(
            patient_id,name,age,gender,preferred_language,
            chief_complaint,reported_symptoms,registered_at
        ) VALUES(?,?,?,?,?,?,?,?)
        """,
        (
            "PID-PERSISTENCE-TEST", "Persistence Test", 30, "Other",
            "English", "cough", "cough", "2026-01-01T10:00:00",
        ),
    )
    database.initialize_database()
    patient = database.fetch_all(
        "SELECT patient_id,name FROM patients WHERE patient_id=?",
        ("PID-PERSISTENCE-TEST",),
    )
    assert patient == [{"patient_id": "PID-PERSISTENCE-TEST", "name": "Persistence Test"}]


def test_doctor_availability_is_validated_and_live(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "doctors.db")
    database.initialize_database()

    available = get_available_doctors("General Medicine")
    assert any(doctor["doctor_id"] == "D001" for doctor in available)
    set_availability("D001", "Unavailable")
    assert all(
        doctor["doctor_id"] != "D001"
        for doctor in get_available_doctors("General Medicine")
    )
    assert next(
        doctor for doctor in get_doctors("General Medicine")
        if doctor["doctor_id"] == "D001"
    )["availability_status"] == "Unavailable"

    with pytest.raises(ValueError, match="Availability must"):
        set_availability("D001", "Busy")
    with pytest.raises(ValueError, match="could not be found"):
        set_availability("D999", "Available")
