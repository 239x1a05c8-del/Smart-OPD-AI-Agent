from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from streamlit.testing.v1 import AppTest

import consultation_slip
import database
from consultation_slip import (
    FONT_NAME,
    generate_hindi_instructions,
    generate_slip_pdf,
    find_unicode_font,
)


def test_hindi_consultation_slip(tmp_path, monkeypatch):
    instructions = generate_hindi_instructions("ROUTINE")
    assert "कृपया" in instructions
    assert find_unicode_font() is not None
    font = pdfmetrics.getFont(FONT_NAME)
    assert font.shapable
    assert all(font.face.charToGlyph.get(ord(char), 0) for char in instructions if not char.isspace())
    patient = {
        "patient_id": "PID-TEST",
        "name": "रवि",
        "age": 55,
        "gender": "Male",
        "reported_symptoms": "chest pain",
        "systolic": 160,
        "diastolic": 100,
        "pulse": 115,
        "temperature": 37.2,
        "triage_status": "ROUTINE",
        "recommended_department": "General Medicine",
        "registered_at": "2026-12-04T10:00:00",
    }
    from reportlab.pdfgen.canvas import Canvas
    draw_string = Canvas.drawString
    rendered = []

    def capture_draw_string(self, x, y, text, *args, **kwargs):
        rendered.append((str(text), kwargs.get("shaping", False)))
        return draw_string(self, x, y, text, *args, **kwargs)

    monkeypatch.setattr(Canvas, "drawString", capture_draw_string)
    path = generate_slip_pdf(patient, None, "Hindi", tmp_path)
    assert path.exists()
    assert path.stat().st_size > 1000
    assert any("रोगी का नाम" in text and shaped for text, shaped in rendered)
    assert any("कृपया" in text and shaped for text, shaped in rendered)


def test_emergency_pdf_is_not_routine(tmp_path):
    patient = {
        "patient_id": "PID-EMERGENCY",
        "name": "Emergency Demo",
        "age": 55,
        "gender": "Male",
        "reported_symptoms": "chest pain, difficulty breathing",
        "systolic": 160,
        "diastolic": 100,
        "pulse": 115,
        "temperature": 37.2,
        "triage_status": "EMERGENCY",
        "recommended_department": "Emergency Department",
        "registered_at": "2026-12-04T10:00:00",
    }
    path = generate_slip_pdf(patient, None, "English", tmp_path)
    assert path.exists()
    assert path.stat().st_size > 1000


def test_consultation_slips_page_generates_hindi_pdf(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "slips.db")
    monkeypatch.setattr(consultation_slip, "ASSETS_DIR", tmp_path / "assets")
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
            "PID-PDF-TEST", "रवि", 30, "Other", "Hindi", "cough", "cough",
            118, 76, 72, 36.8, "ROUTINE", "Pulmonology",
            "2026-01-01T10:00:00",
        ),
    )
    conn.commit()
    conn.close()
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    next(widget for widget in app.radio if widget.label == "Navigation").set_value("Consultation Slips")
    app.run()
    next(widget for widget in app.radio if widget.label == "Slip Language").set_value("Hindi")
    app.run()
    next(button for button in app.button if button.label == "Generate PDF").click()
    app.run()

    pdf_path = tmp_path / "assets" / "generated" / "PID-PDF-TEST_hi_consultation_slip.pdf"
    assert pdf_path.exists()
    assert pdf_path.stat().st_size > 1000
    assert any("Consultation slip generated" in item.value for item in app.success)
    assert any(item.label == "Download PDF" for item in app.get("download_button"))
    assert not app.exception
