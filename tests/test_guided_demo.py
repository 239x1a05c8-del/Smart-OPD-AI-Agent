from pathlib import Path
import time

from streamlit.testing.v1 import AppTest

import database
import guided_demo


def isolate_demo_storage(monkeypatch, tmp_path):
    demo_dir = tmp_path / "guided_demo"
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "live.db")
    monkeypatch.setattr(guided_demo, "DEMO_DATA_DIR", demo_dir)
    monkeypatch.setattr(guided_demo, "DEMO_DB_PATH", demo_dir / "demo.db")
    monkeypatch.setattr(guided_demo, "DEMO_PDF_DIR", demo_dir / "generated")
    database.initialize_database()


def test_guided_demo_executes_every_module_in_isolated_storage(monkeypatch, tmp_path):
    isolate_demo_storage(monkeypatch, tmp_path)
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=30).run()
    next(widget for widget in app.radio if widget.label == "Navigation").set_value("Guided Demo")
    app.run()
    assert not app.exception

    next(button for button in app.button if button.label == "Explore Individual Modules").click()
    app.run()
    next(button for button in app.button if button.label == "Next Module").click()
    app.run()
    assert app.session_state["guided_demo_current"] == 2
    next(button for button in app.button if button.label == "Previous Module").click()
    app.run()
    assert app.session_state["guided_demo_current"] == 1
    next(button for button in app.button if button.label == "Next Module").click()
    app.run()
    for expected_module in range(3, 13):
        next(button for button in app.button if button.label == "Next Module").click()
        app.run()
        assert not app.exception, f"Guided Demo module {expected_module} raised: {app.exception}"
        if expected_module == 5:
            next(button for button in app.button if button.label == "Confirm department").click()
            app.run()
            assert not app.exception
        elif expected_module == 6:
            next(
                widget for widget in app.selectbox
                if widget.label == "Filter live demo roster by department"
            ).set_value("All")
            app.run()
            assert not app.exception
        elif expected_module == 7:
            assert app.session_state["guided_demo_results"][7]["current_status"] == "In Consultation"
            next(button for button in app.button if button.label == "Mark DEMO token completed").click()
            app.run()
            assert app.session_state["guided_demo_results"][7]["current_status"] == "Completed"
        elif expected_module == 8:
            download_labels = {
                widget.label for widget in app.get("download_button")
            }
            assert "Download English consultation slip" in download_labels
            assert "Download Hindi consultation slip" in download_labels

    results = app.session_state["guided_demo_results"]
    assert set(results) == set(range(1, 13))
    assert all(result["status"] == "PASS" for result in results.values())
    assert results[3]["output"]["missing_or_ambiguous"] == []
    assert results[2]["patient"]["patient_id"].startswith("DEMO-PID-")
    assert results[4]["triage"]["triage_status"] == "ROUTINE"
    assert results[6]["available_doctors"]
    assert results[7]["token"]["token_number"].startswith("OPD-")
    assert results[7]["current_status"] == "Completed"
    assert Path(results[8]["english_pdf"]).is_file()
    assert results[8]["hindi_pdf"] and Path(results[8]["hindi_pdf"]).is_file()
    assert results[10]["triage"]["triage_status"] == "EMERGENCY"
    assert results[10]["output"]["ordinary_token"] == "Not permitted"
    assert {"chest pain", "sweating", "severe breathing difficulty"}.issubset(
        set(results[10]["output"]["red_flags"])
    )
    assert results[11]["triage"]["triage_status"] == "MANUAL REVIEW"
    assert {"blood pressure", "pulse", "temperature"}.issubset(
        set(results[11]["output"]["missing_information"])
    )
    assert results[12]["missing_actions"] == []

    with guided_demo.demo_database():
        demo_patients = database.fetch_all("SELECT * FROM patients")
        demo_tokens = database.fetch_all("SELECT * FROM tokens")
        demo_audit = database.fetch_all("SELECT * FROM audit_logs")
        emergency_tokens = database.fetch_all(
            "SELECT token_id FROM tokens WHERE patient_id=?",
            (results[10]["patient"]["patient_id"],),
        )
        review_tokens = database.fetch_all(
            "SELECT token_id FROM tokens WHERE patient_id=?",
            (results[11]["patient"]["patient_id"],),
        )
    live_patients = database.fetch_all("SELECT * FROM patients")
    live_tokens = database.fetch_all("SELECT * FROM tokens")
    live_audit = database.fetch_all("SELECT * FROM audit_logs")
    assert len(demo_patients) == 3
    assert len(demo_tokens) == 1
    assert len(demo_audit) >= 6
    assert emergency_tokens == []
    assert review_tokens == []
    assert live_patients == []
    assert live_tokens == []
    assert live_audit == []

    next(button for button in app.button if button.label == "Next Module").click()
    app.run()
    assert any("SMART OPD DEMONSTRATION COMPLETED" in str(item.value) for item in app.markdown)
    completion_text = "\n".join(str(item.value) for item in app.markdown)
    assert "Modules demonstrated: 12" in completion_text
    assert "Smart OPD combines patient information extraction" in completion_text

    next(button for button in app.button if button.label == "Restart Demo").click()
    app.run()
    for expected_module in range(2, 13):
        next(button for button in app.button if button.label == "Next Module").click()
        app.run()
        assert not app.exception, f"Repeated guided demo module {expected_module} raised: {app.exception}"
    with guided_demo.demo_database():
        repeated_tokens = database.fetch_all("SELECT token_number FROM tokens")
        repeated_patients = database.fetch_all("SELECT patient_id FROM patients")
    token_numbers = [token["token_number"] for token in repeated_tokens]
    patient_ids = [patient["patient_id"] for patient in repeated_patients]
    assert len(token_numbers) == 2
    assert len(set(token_numbers)) == 2
    assert len(patient_ids) == len(set(patient_ids)) == 6


def test_guided_demo_timer_controls_and_reset_do_not_touch_live_storage(monkeypatch, tmp_path):
    isolate_demo_storage(monkeypatch, tmp_path)
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=30).run()
    next(widget for widget in app.radio if widget.label == "Navigation").set_value("Guided Demo")
    app.run()

    next(button for button in app.button if button.label == "Start Demo").click()
    app.run()
    assert app.session_state["guided_demo_active"] is True
    assert app.session_state["guided_demo_manual"] is False
    next(button for button in app.button if button.label == "Pause Demo").click()
    app.run()
    assert app.session_state["guided_demo_paused"] is True
    assert not next(button for button in app.button if button.label == "Resume Demo").disabled
    next(button for button in app.button if button.label == "Resume Demo").click()
    app.run()
    assert app.session_state["guided_demo_paused"] is False
    assert not next(button for button in app.button if button.label == "Pause Demo").disabled

    app.session_state["guided_demo_started_at"] = time.time() - 130
    app.session_state["guided_demo_stage_started_at"] = time.time() - 90
    app.run()
    assert app.session_state["guided_demo_current"] == 2
    assert app.session_state["guided_demo_completed"] is False
    app.session_state["guided_demo_stage_started_at"] = time.time() - 90
    app.run()
    assert app.session_state["guided_demo_current"] == 3
    assert 3 in app.session_state["guided_demo_results"]

    next(checkbox for checkbox in app.checkbox if checkbox.label.startswith("I understand")).set_value(True)
    app.run()
    next(button for button in app.button if button.label == "Reset DEMO Data").click()
    app.run()
    assert not app.exception
    assert app.session_state["guided_demo_active"] is False
    with guided_demo.demo_database():
        assert database.fetch_all("SELECT * FROM patients") == []
        assert database.fetch_all("SELECT * FROM tokens") == []
    assert database.fetch_all("SELECT * FROM patients") == []

    next(button for button in app.button if button.label == "Exit Demo").click()
    app.run()
    assert next(widget for widget in app.radio if widget.label == "Navigation").value == "Dashboard"
