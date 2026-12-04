from datetime import datetime
from pathlib import Path

from streamlit.testing.v1 import AppTest

import database


def test_token_management_allocates_room_for_routine_patient(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "token-management.db")
    database.initialize_database()
    conn = database.get_connection()
    conn.execute(
        """
        INSERT INTO patients(
            patient_id,name,age,gender,preferred_language,chief_complaint,
            reported_symptoms,systolic,diastolic,pulse,temperature,
            triage_status,recommended_department,registered_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            "PID-QUEUE-TEST", "Queue Test Patient", 30, "Other", "English",
            "Mild cough", "mild cough", 118, 76, 72, 36.8, "ROUTINE",
            "General Medicine", datetime.now().isoformat(timespec="seconds"),
        ),
    )
    conn.commit()
    conn.close()

    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    app.radio[0].set_value("Token Management")
    app.run()
    assert any("Generate Token" == button.label for button in app.button)

    next(button for button in app.button if button.label == "Generate Token").click()
    app.run()

    tokens = database.fetch_all(
        "SELECT token_number,consultation_room,status FROM tokens WHERE patient_id=?",
        ("PID-QUEUE-TEST",),
    )
    assert len(tokens) == 1
    assert tokens[0]["token_number"].startswith("OPD-")
    assert tokens[0]["consultation_room"] == "GM-101"
    assert tokens[0]["status"] == "Waiting"
    assert any("Room GM-101" in item.value for item in app.success)
    assert not app.exception

    next(button for button in app.button if button.label == "Mark In Consultation").click()
    app.run()
    status = database.fetch_all(
        "SELECT status FROM tokens WHERE patient_id=?",
        ("PID-QUEUE-TEST",),
    )[0]["status"]
    assert status == "In Consultation"

    next(button for button in app.button if button.label == "Mark Completed").click()
    app.run()
    status = database.fetch_all(
        "SELECT status FROM tokens WHERE patient_id=?",
        ("PID-QUEUE-TEST",),
    )[0]["status"]
    assert status == "Completed"
    assert not any(button.label == "Cancel Token" for button in app.button)
    assert any("completed and has no further available actions" in item.value for item in app.caption)
    assert not app.exception
