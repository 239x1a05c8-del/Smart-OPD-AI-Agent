from pathlib import Path

from streamlit.testing.v1 import AppTest

import database


def test_doctor_availability_buttons_update_the_selected_doctor(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "doctor-page.db")
    database.initialize_database()
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    next(widget for widget in app.radio if widget.label == "Navigation").set_value("Doctor Availability")
    app.run()
    next(
        widget for widget in app.selectbox
        if widget.label == "Filter by department"
    ).set_value("General Medicine")
    app.run()

    next(button for button in app.button if button.label == "Mark Unavailable").click()
    app.run()
    status = database.fetch_all(
        "SELECT availability_status FROM doctors WHERE doctor_id='D001'"
    )[0]["availability_status"]
    assert status == "Unavailable"

    next(button for button in app.button if button.label == "Mark Available").click()
    app.run()
    status = database.fetch_all(
        "SELECT availability_status FROM doctors WHERE doctor_id='D001'"
    )[0]["availability_status"]
    assert status == "Available"
    assert not app.exception
