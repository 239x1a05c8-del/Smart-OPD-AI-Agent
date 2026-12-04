from streamlit.testing.v1 import AppTest
from pathlib import Path

import database
import pytest
from token_manager import allocate_token


def test_registration_vitals_start_blank_and_are_required(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "registration.db")
    database.initialize_database()
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    patient_count_before = len(database.fetch_all("SELECT patient_id FROM patients"))
    app = AppTest.from_file(app_path, default_timeout=20).run()
    app.radio[0].set_value("Register Patient")
    app.run()

    vital_labels = {"Systolic BP", "Diastolic BP", "Pulse (BPM)", "Temperature (°C)"}
    vital_inputs = {
        widget.label: widget
        for widget in app.number_input
        if widget.label in vital_labels
    }
    assert set(vital_inputs) == vital_labels
    assert all(widget.value is None for widget in vital_inputs.values())

    for widget in app.text_input:
        if widget.label == "Full Name*":
            widget.set_value("Vitals Validation Test")
        elif widget.label == "Phone Number*":
            widget.set_value("9876543210")
    for widget in app.number_input:
        if widget.label == "Age*":
            widget.set_value(30)
    for button in app.button:
        if button.label == "Register Patient":
            button.click()
            break
    app.run()

    errors = [item.value for item in app.error]
    assert any("Systolic BP is required" in error for error in errors)
    assert any("Diastolic BP is required" in error for error in errors)
    assert any("Pulse is required" in error for error in errors)
    assert any("Temperature is required" in error for error in errors)
    assert len(database.fetch_all("SELECT patient_id FROM patients")) == patient_count_before


def fill_registration(app, *, age, symptoms, vitals):
    for widget in app.text_input:
        if widget.label == "Full Name*":
            widget.set_value("Workflow Test Patient")
        elif widget.label == "Phone Number*":
            widget.set_value("9876543210")
    for widget in app.number_input:
        if widget.label == "Age*":
            widget.set_value(age)
        elif widget.label == "Systolic BP":
            widget.set_value(vitals.get("systolic"))
        elif widget.label == "Diastolic BP":
            widget.set_value(vitals.get("diastolic"))
        elif widget.label == "Pulse (BPM)":
            widget.set_value(vitals.get("pulse"))
        elif widget.label == "Temperature (°C)":
            widget.set_value(vitals.get("temperature"))
    for widget in app.text_area:
        if widget.label == "Reported Symptoms":
            widget.set_value(symptoms)


def test_routine_registration_can_receive_a_token_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "workflow.db")
    database.initialize_database()
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    next(widget for widget in app.radio if widget.label == "Navigation").set_value("Register Patient")
    app.run()
    fill_registration(
        app,
        age=30,
        symptoms="mild cough",
        vitals={"systolic": 118, "diastolic": 76, "pulse": 72, "temperature": 36.8},
    )
    next(button for button in app.button if button.label == "Register Patient").click()
    app.run()
    patient = database.fetch_all("SELECT * FROM patients")
    assert len(patient) == 1
    assert patient[0]["triage_status"] == "ROUTINE"
    assert patient[0]["recommended_department"] == "Pulmonology"

    next(widget for widget in app.radio if widget.label == "Navigation").set_value("Token Management")
    app.run()
    next(button for button in app.button if button.label == "Generate Token").click()
    app.run()
    tokens = database.fetch_all("SELECT * FROM tokens")
    assert len(tokens) == 1
    assert tokens[0]["patient_id"] == patient[0]["patient_id"]
    assert tokens[0]["status"] == "Waiting"
    assert tokens[0]["department"] == "Pulmonology"
    assert not app.exception


def test_emergency_registration_escalates_with_blank_vitals_and_no_token(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "emergency.db")
    database.initialize_database()
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    next(widget for widget in app.radio if widget.label == "Navigation").set_value("Register Patient")
    app.run()
    fill_registration(
        app,
        age=0,
        symptoms="chest pain",
        vitals={"systolic": None, "diastolic": None, "pulse": None, "temperature": None},
    )
    next(button for button in app.button if button.label == "Register Patient").click()
    app.run()
    patient = database.fetch_all("SELECT * FROM patients")
    assert len(patient) == 1
    assert patient[0]["triage_status"] == "EMERGENCY"
    assert patient[0]["emergency_alert"] == 1
    assert patient[0]["age"] is None
    assert patient[0]["systolic"] is None
    assert database.fetch_all("SELECT * FROM tokens") == []
    with pytest.raises(ValueError, match="Ordinary"):
        allocate_token(patient[0]["patient_id"], "D010", "Emergency Department", "EMERGENCY")
    assert not app.exception


def test_ai_triage_extracts_reviews_and_allocates_a_routine_patient(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "ai-triage.db")
    database.initialize_database()
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    next(widget for widget in app.radio if widget.label == "Navigation").set_value("AI Triage Agent")
    app.run()
    next(
        widget for widget in app.text_area
        if widget.label == "Paste free-text patient description"
    ).set_value(
        "Patient name is Meera, age 30. She has a mild cough. "
        "BP is 118/76, pulse is 72 and temperature is 36.8 degrees Celsius."
    )
    next(button for button in app.button if button.label == "Extract & Assess").click()
    app.run()
    assert any("ROUTINE" in str(item.value) for item in app.markdown)
    next(button for button in app.button if button.label == "Confirm and Allocate Token").click()
    app.run()

    patients = database.fetch_all("SELECT * FROM patients")
    tokens = database.fetch_all("SELECT * FROM tokens")
    assert len(patients) == 1
    assert patients[0]["name"] == "Meera"
    assert patients[0]["triage_status"] == "ROUTINE"
    assert len(tokens) == 1
    assert tokens[0]["patient_id"] == patients[0]["patient_id"]
    assert not app.exception
