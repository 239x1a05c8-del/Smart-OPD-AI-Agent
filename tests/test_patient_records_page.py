from pathlib import Path

from streamlit.testing.v1 import AppTest

import database


def prepare_test_database(monkeypatch, tmp_path):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "pages.db")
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
            "PID-PAGE-TEST", "Page Test Patient", 30, "Other", "English",
            "Mild cough", "mild cough", 118, 76, 72, 36.8, "ROUTINE",
            "General Medicine", "2026-01-01T10:00:00",
        ),
    )
    conn.commit()
    conn.close()


def test_patient_records_does_not_render_streamlit_object_repr(monkeypatch, tmp_path):
    prepare_test_database(monkeypatch, tmp_path)
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    app.radio[0].set_value("Patient Records")
    app.run()

    rendered = "\n".join(
        str(element.value)
        for element_type in ("markdown", "text", "caption", "json", "subheader")
        for element in app.get(element_type)
    )
    assert not app.exception
    assert "Patient Overview" in rendered
    assert "DeltaGenerator" not in rendered


def test_dashboard_renders_metrics_and_department_distribution(monkeypatch, tmp_path):
    prepare_test_database(monkeypatch, tmp_path)
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()

    rendered = "\n".join(
        str(element.value)
        for element_type in ("markdown", "text", "caption", "subheader")
        for element in app.get(element_type)
    ).upper()
    assert not app.exception
    for label in (
        "TOTAL REGISTERED",
        "PATIENTS WAITING",
        "EMERGENCY ALERTS",
        "DOCTORS AVAILABLE",
        "TOKENS ALLOCATED",
        "COMPLETED",
        "PATIENT DISTRIBUTION BY DEPARTMENT",
    ):
        assert label in rendered


def test_every_sidebar_page_renders_without_runtime_errors(monkeypatch, tmp_path):
    prepare_test_database(monkeypatch, tmp_path)
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    pages = [
        "Dashboard", "Register Patient", "AI Triage Agent", "Doctor Availability",
        "Token Management", "Patient Records", "Consultation Slips", "About the Agent",
    ]

    for page in pages:
        next(widget for widget in app.radio if widget.label == "Navigation").set_value(page)
        app.run()
        assert not app.exception, f"{page} raised a runtime error: {app.exception}"
        rendered = "\n".join(
            str(element.value)
            for element_type in ("markdown", "text", "caption", "subheader")
            for element in app.get(element_type)
        )
        assert page in rendered
