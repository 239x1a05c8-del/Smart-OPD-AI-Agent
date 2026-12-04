import sqlite3
import time
from datetime import date, datetime
from pathlib import Path

import database
import pandas as pd
import streamlit as st
from audit_logger import log_action
from consultation_slip import (
    generate_hindi_instructions,
    generate_slip_pdf,
)
from config import DATA_DIR
from department_router import ROUTES, recommend_department
from doctor_database import get_available_doctors, get_doctors
from symptom_extractor import extract_patient_info
from token_manager import allocate_token, update_token_status
from triage_agent import assess_patient


MODULES = [
    "Main Dashboard",
    "Patient Registration",
    "AI Information Extraction",
    "AI Triage Assessment",
    "Department Routing",
    "Doctor Availability",
    "Token Management",
    "Consultation Slip",
    "Patient Records",
    "Emergency Detection",
    "Manual Review",
    "Audit Logs",
]
MODULE_STARTS = (0, 10, 22, 34, 47, 57, 68, 82, 92, 100, 110, 116)
MODULE_DURATIONS = tuple(
    MODULE_STARTS[index + 1] - MODULE_STARTS[index]
    for index in range(len(MODULE_STARTS) - 1)
) + (4,)
MODULE_DEPENDENCIES = {
    3: (2,),
    4: (2, 3),
    5: (2, 3, 4),
    6: (2, 5),
    7: (2, 4, 5, 6),
    8: (2, 7),
    9: (2,),
}
DEMO_DATA_DIR = DATA_DIR / "guided_demo"
DEMO_DB_PATH = DEMO_DATA_DIR / "smart_opd_demo.db"
DEMO_PDF_DIR = DEMO_DATA_DIR / "generated"


def demo_database():
    return database.using_database(DEMO_DB_PATH, DEMO_DATA_DIR)


def initialize_demo_database():
    with demo_database():
        database.initialize_database()


def reset_demo_database():
    with demo_database():
        database.initialize_database()
        conn = database.get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM tokens")
            conn.execute("DELETE FROM patients")
            conn.execute("DELETE FROM audit_logs")
            conn.execute(
                """
                UPDATE doctors
                SET allocated_tokens=0,
                    availability_status=CASE
                        WHEN doctor_id='D009' THEN 'Unavailable'
                        ELSE 'Available'
                    END
                """
            )
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            raise
        finally:
            conn.close()
    if DEMO_PDF_DIR.exists():
        for pdf_path in DEMO_PDF_DIR.glob("DEMO-*.pdf"):
            pdf_path.unlink()


def _next_patient_id(prefix):
    today = date.today().strftime("%Y%m%d")
    patient_prefix = f"{prefix}-{today}-"
    conn = database.get_connection()
    try:
        sequence = conn.execute(
            """
            SELECT COALESCE(MAX(CAST(substr(patient_id, ?) AS INTEGER)),0)
            FROM patients WHERE patient_id LIKE ?
            """,
            (len(patient_prefix) + 1, f"{patient_prefix}%"),
        ).fetchone()[0]
    finally:
        conn.close()
    return f"{patient_prefix}{sequence + 1:04d}"


def _registered_at():
    return datetime.now().isoformat(timespec="seconds")


def _routine_patient_record(patient_id):
    return {
        "patient_id": patient_id,
        "name": "Ananya Iyer",
        "age": 32,
        "gender": "Female",
        "phone": "9999999999",
        "preferred_language": "English",
        "chief_complaint": "Mild cough and fever",
        "reported_symptoms": "Mild cough and fever for one day.",
        "systolic": 118,
        "diastolic": 76,
        "pulse": 72,
        "temperature": 36.8,
        "additional_notes": "DEMO DATA · Guided Demo registration",
        "triage_status": "PENDING",
        "recommended_department": None,
        "requires_human_review": 0,
        "emergency_alert": 0,
        "registered_at": _registered_at(),
    }


def _register_patient(register_patient, record, valid_phone, allow_incomplete_vitals=False):
    if not record["name"].strip():
        raise ValueError("A patient name is required.")
    if not valid_phone(record["phone"]):
        raise ValueError("A valid demo phone number is required.")
    if not 1 <= record["age"] <= 120:
        raise ValueError("Age must be between 1 and 120.")
    for field, low, high in (
        ("systolic", 70, 240),
        ("diastolic", 40, 140),
        ("pulse", 30, 220),
        ("temperature", 30, 43),
    ):
        value = record[field]
        if value is None and allow_incomplete_vitals:
            continue
        if value is None or not low <= value <= high:
            raise ValueError(f"{field.replace('_', ' ').title()} is missing or outside the valid range.")
    if (
        record["systolic"] is not None
        and record["diastolic"] is not None
        and record["systolic"] <= record["diastolic"]
    ):
        raise ValueError("Systolic BP must be greater than diastolic BP.")
    if not record["reported_symptoms"].strip():
        raise ValueError("At least one symptom is required.")
    register_patient(record)


def _patient_from_results(results, module_number=2):
    patient = results[module_number]["patient"]
    return patient


def _patient_row(patient_id):
    rows = database.fetch_all(
        "SELECT * FROM patients WHERE patient_id=?",
        (patient_id,),
    )
    if not rows:
        raise ValueError(f"DEMO DATA patient {patient_id} could not be found.")
    return rows[0]


def _status_record(status, output, **extra):
    return {"status": status, "output": output, **extra}


def run_demo_module(module_number, results, register_patient, valid_phone):
    if module_number not in range(1, 13):
        raise ValueError("Guided Demo module number must be from 1 through 12.")

    with demo_database():
        database.initialize_database()

        if module_number == 1:
            today = date.today().isoformat()
            patients = database.fetch_all("SELECT * FROM patients ORDER BY registered_at DESC")
            tokens = database.fetch_all(
                "SELECT * FROM tokens WHERE allocation_date=? ORDER BY token_id DESC",
                (today,),
            )
            doctors = get_doctors()
            waiting = sum(token["status"] == "Waiting" for token in tokens)
            emergency = sum(patient["triage_status"] == "EMERGENCY" for patient in patients)
            available = sum(
                doctor["availability_status"] == "Available" for doctor in doctors
            )
            completed = sum(token["status"] == "Completed" for token in tokens)
            distribution = database.fetch_all(
                """
                SELECT COALESCE(recommended_department,'Unassigned') AS department,
                       COUNT(*) AS patients
                FROM patients GROUP BY recommended_department ORDER BY patients DESC
                """
            )
            doctor_distribution = database.fetch_all(
                """
                SELECT department,COUNT(*) AS doctors
                FROM doctors GROUP BY department ORDER BY doctors DESC,department
                """
            )
            return _status_record(
                "PASS",
                {
                    "registered_patients": len(patients),
                    "waiting_patients": waiting,
                    "emergency_alerts": emergency,
                    "available_doctors": available,
                    "tokens_allocated_today": len(tokens),
                    "completed_tokens_today": completed,
                    "department_distribution": distribution,
                },
                patients=patients[:8],
                tokens=tokens,
                doctor_distribution=doctor_distribution,
            )

        if module_number == 2:
            patient_id = _next_patient_id("DEMO-PID")
            patient = _routine_patient_record(patient_id)
            _register_patient(register_patient, patient, valid_phone)
            return _status_record(
                "PASS",
                {"patient_id": patient_id, "validated": True, "label": "DEMO DATA"},
                patient=patient,
            )

        if module_number == 3:
            patient = _patient_from_results(results)
            free_text = (
                f"Name: {patient['name']}, age {patient['age']}. "
                f"Reports {patient['reported_symptoms']} BP "
                f"{patient['systolic']}/{patient['diastolic']}, pulse "
                f"{patient['pulse']}, temperature {patient['temperature']} degrees Celsius."
            )
            extracted = extract_patient_info(free_text)
            log_action(
                "Information extraction",
                patient["patient_id"],
                "DEMO DATA · structured fields extracted from free text",
            )
            log_action(
                "Extracted information confirmation",
                patient["patient_id"],
                "DEMO DATA · guided workflow extraction",
            )
            missing = extracted["missing_fields"]
            status = "PASS" if not missing else "WARNING"
            return _status_record(
                status,
                {"free_text": free_text, "extracted": extracted, "missing_or_ambiguous": missing},
                extracted=extracted,
            )

        if module_number == 4:
            patient = _patient_from_results(results)
            extracted = results[3]["extracted"]
            triage = assess_patient(extracted)
            conn = database.get_connection()
            try:
                conn.execute(
                    """
                    UPDATE patients
                    SET triage_status=?,recommended_department=?,
                        requires_human_review=?,emergency_alert=?
                    WHERE patient_id=?
                    """,
                    (
                        triage["triage_status"],
                        triage["recommended_department"],
                        int(triage["requires_human_review"]),
                        int(triage["emergency_alert"]),
                        patient["patient_id"],
                    ),
                )
                conn.commit()
            finally:
                conn.close()
            log_action(
                "Triage assessment",
                patient["patient_id"],
                f"DEMO DATA · {triage['triage_status']}",
            )
            return _status_record(
                "PASS",
                {
                    "triage": triage,
                    "next_action": (
                        "Confirm department and proceed to a doctor"
                        if triage["token_eligible"]
                        else "Hold token allocation for escalation or staff review"
                    ),
                },
                triage=triage,
            )

        if module_number == 5:
            patient = _patient_from_results(results)
            triage = results[4]["triage"]
            department = (
                recommend_department(
                    results[3]["extracted"]["symptoms"],
                    results[3]["extracted"]["age"],
                )
                if triage["triage_status"] == "ROUTINE"
                else triage["recommended_department"]
            )
            conn = database.get_connection()
            try:
                conn.execute(
                    "UPDATE patients SET recommended_department=? WHERE patient_id=?",
                    (department, patient["patient_id"]),
                )
                conn.commit()
            finally:
                conn.close()
            matched = [
                {"symptom": symptom, "department": target}
                for symptom in results[3]["extracted"]["symptoms"]
                for keyword, target in ROUTES.items()
                if keyword in symptom
            ]
            log_action(
                "Department routing",
                patient["patient_id"],
                f"DEMO DATA · recommended={department}",
            )
            return _status_record(
                "PASS",
                {"recommended_department": department, "symptom_routes": matched},
                department=department,
            )

        if module_number == 6:
            department = results[5]["department"]
            doctors = get_doctors()
            available_doctors = get_available_doctors(department)
            log_action(
                "Doctor lookup",
                _patient_from_results(results)["patient_id"],
                f"DEMO DATA · department={department}",
            )
            return _status_record(
                "PASS" if doctors else "WARNING",
                {
                    "department_filter": department,
                    "available_doctors": available_doctors,
                    "doctor_roster": doctors,
                },
                doctors=doctors,
                available_doctors=available_doctors,
            )

        if module_number == 7:
            patient = _patient_from_results(results)
            triage = results[4]["triage"]
            if not triage["token_eligible"]:
                return _status_record(
                    "WARNING",
                    {"token_eligible": False, "reason": "Triage result prohibits an ordinary OPD token."},
                )
            doctors = results[6]["available_doctors"]
            department = results[5]["department"]
            doctor = next(
                (
                    candidate
                    for candidate in doctors
                    if candidate["department"] == department
                ),
                None,
            )
            if doctor is None:
                return _status_record(
                    "WARNING",
                    {"token_eligible": True, "reason": f"No available doctor in {department}."},
                )
            allocation = allocate_token(
                patient["patient_id"],
                doctor["doctor_id"],
                department,
                triage["triage_status"],
            )
            waiting_token = database.fetch_all(
                "SELECT * FROM tokens WHERE token_number=?",
                (allocation["token_number"],),
            )[0]
            update_token_status(allocation["token_number"], "In Consultation")
            current_token = database.fetch_all(
                "SELECT * FROM tokens WHERE token_number=?",
                (allocation["token_number"],),
            )[0]
            return _status_record(
                "PASS",
                {
                    "allocation": allocation,
                    "verified_in_demo_database": True,
                    "status_transition": [waiting_token["status"], current_token["status"]],
                    "current_status": current_token["status"],
                },
                token=allocation,
                current_status=current_token["status"],
            )

        if module_number == 8:
            patient = _patient_row(_patient_from_results(results)["patient_id"])
            allocation = results.get(7, {}).get("token")
            token = None
            if allocation:
                token_rows = database.fetch_all(
                    "SELECT * FROM tokens WHERE token_number=?",
                    (allocation["token_number"],),
                )
                if token_rows:
                    token_row = token_rows[0]
                    doctor_rows = database.fetch_all(
                        "SELECT name FROM doctors WHERE doctor_id=?",
                        (token_row["doctor_id"],),
                    )
                    token = {
                        "token_number": token_row["token_number"],
                        "doctor_name": doctor_rows[0]["name"] if doctor_rows else "Unassigned",
                        "consultation_room": token_row["consultation_room"],
                    }
            english_path = generate_slip_pdf(
                patient, token, "English", output_dir=DEMO_PDF_DIR
            )
            hindi_path = None
            hindi_warning = None
            try:
                hindi_path = generate_slip_pdf(
                    patient, token, "Hindi", output_dir=DEMO_PDF_DIR
                )
            except RuntimeError as exc:
                hindi_warning = str(exc)
            status = "WARNING" if hindi_warning else "PASS"
            return _status_record(
                status,
                {
                    "patient": patient,
                    "token": token,
                    "english_instructions": (
                        "Please wait in the assigned OPD waiting area. Keep your token number available."
                    ),
                    "hindi_instructions": generate_hindi_instructions(
                        patient["triage_status"]
                    ),
                    "english_pdf": str(english_path),
                    "hindi_pdf": str(hindi_path) if hindi_path else None,
                    "hindi_warning": hindi_warning,
                },
                english_pdf=str(english_path),
                hindi_pdf=str(hindi_path) if hindi_path else None,
            )

        if module_number == 9:
            patient_id = _patient_from_results(results)["patient_id"]
            patients = database.fetch_all(
                """
                SELECT * FROM patients
                WHERE patient_id LIKE 'DEMO-PID-%'
                ORDER BY registered_at DESC
                """
            )
            selected = _patient_row(patient_id)
            search_matches = database.fetch_all(
                """
                SELECT patient_id,name,triage_status,recommended_department
                FROM patients
                WHERE patient_id LIKE ? OR name LIKE ?
                ORDER BY registered_at DESC
                """,
                (f"%{selected['patient_id']}%", f"%{selected['name']}%"),
            )
            triage_history = database.fetch_all(
                """
                SELECT action,details,timestamp FROM audit_logs
                WHERE patient_id=? AND action LIKE '%Triage%'
                ORDER BY log_id DESC
                """,
                (patient_id,),
            )
            return _status_record(
                "PASS",
                {
                    "patient_count": len(patients),
                    "search_query": selected["name"],
                    "search_matches": search_matches,
                    "patient_details": selected,
                    "triage_history": triage_history,
                },
                patients=patients,
                patient=selected,
            )

        if module_number == 10:
            patient_id = _next_patient_id("DEMO-EMERGENCY")
            free_text = (
                "Name: Amit Sharma, age 55. Chest pain, sweating and severe breathing "
                "difficulty. BP 160/100, pulse 115, temperature 37.2 C."
            )
            extracted = extract_patient_info(free_text)
            triage = assess_patient(extracted)
            if triage["triage_status"] != "EMERGENCY":
                raise RuntimeError(
                    "The emergency scenario did not return EMERGENCY from the live triage engine."
                )
            patient = {
                "patient_id": patient_id,
                "name": "Amit Sharma",
                "age": 55,
                "gender": "Male",
                "phone": "9999999998",
                "preferred_language": "English",
                "chief_complaint": "Chest pain, sweating and severe breathing difficulty",
                "reported_symptoms": ", ".join(extracted["symptoms"]),
                "systolic": 160,
                "diastolic": 100,
                "pulse": 115,
                "temperature": 37.2,
                "additional_notes": "DEMO DATA · emergency escalation scenario",
                "triage_status": triage["triage_status"],
                "recommended_department": triage["recommended_department"],
                "requires_human_review": int(triage["requires_human_review"]),
                "emergency_alert": int(triage["emergency_alert"]),
                "registered_at": _registered_at(),
            }
            _register_patient(register_patient, patient, valid_phone)
            log_action(
                "Emergency escalation",
                patient_id,
                "DEMO DATA · chest pain, sweating, severe breathing difficulty",
            )
            try:
                allocate_token(
                    patient_id,
                    "D010",
                    "Emergency Department",
                    triage["triage_status"],
                )
            except ValueError as exc:
                rejection = str(exc)
            else:
                raise RuntimeError("The token manager unexpectedly accepted an emergency patient.")
            if database.fetch_all(
                "SELECT token_id FROM tokens WHERE patient_id=?",
                (patient_id,),
            ):
                raise RuntimeError("An emergency patient received a token in demo storage.")
            return _status_record(
                "PASS",
                {
                    "patient": patient,
                    "triage": triage,
                    "red_flags": extracted["symptoms"],
                    "escalation_instructions": triage["reason"],
                    "human_assessment_required": triage["requires_human_review"],
                    "ordinary_token": "Not permitted",
                    "token_manager_rejection": rejection,
                },
                patient=patient,
                triage=triage,
            )

        if module_number == 11:
            patient_id = _next_patient_id("DEMO-REVIEW")
            free_text = (
                "Name: Kabir Mehta, age 41. Mild cough. Blood pressure, pulse and "
                "temperature were not recorded."
            )
            extracted = extract_patient_info(free_text)
            triage = assess_patient(extracted)
            if triage["triage_status"] != "MANUAL REVIEW":
                raise RuntimeError(
                    "The incomplete-vitals scenario did not return MANUAL REVIEW."
                )
            patient = {
                "patient_id": patient_id,
                "name": "Kabir Mehta",
                "age": 41,
                "gender": "Male",
                "phone": "9999999997",
                "preferred_language": "English",
                "chief_complaint": "Mild cough",
                "reported_symptoms": "mild cough",
                "systolic": None,
                "diastolic": None,
                "pulse": None,
                "temperature": None,
                "additional_notes": "DEMO DATA · incomplete vitals require staff review",
                "triage_status": triage["triage_status"],
                "recommended_department": triage["recommended_department"],
                "requires_human_review": int(triage["requires_human_review"]),
                "emergency_alert": int(triage["emergency_alert"]),
                "registered_at": _registered_at(),
            }
            _register_patient(
                register_patient,
                patient,
                valid_phone,
                allow_incomplete_vitals=True,
            )
            try:
                allocate_token(
                    patient_id,
                    "D001",
                    "General Medicine",
                    triage["triage_status"],
                )
            except ValueError as exc:
                rejection = str(exc)
            else:
                raise RuntimeError("The token manager unexpectedly accepted a manual-review patient.")
            return _status_record(
                "PASS",
                {
                    "patient": patient,
                    "triage": triage,
                    "missing_information": extracted["missing_fields"],
                    "ordinary_token": "Not permitted",
                    "token_manager_rejection": rejection,
                },
                patient=patient,
                triage=triage,
            )

        logs = database.fetch_all(
            "SELECT action,patient_id,details,timestamp FROM audit_logs ORDER BY log_id DESC"
        )
        required_actions = {
            "Patient registration",
            "Information extraction",
            "Extracted information confirmation",
            "Triage assessment",
            "Doctor lookup",
            "Token allocation",
            "Emergency escalation",
        }
        found_actions = {entry["action"] for entry in logs}
        missing_actions = sorted(required_actions - found_actions)
        return _status_record(
            "PASS" if not missing_actions else "WARNING",
            {
                "audit_log_count": len(logs),
                "required_actions": sorted(required_actions),
                "missing_actions": missing_actions,
                "records": logs[:25],
            },
            logs=logs,
            missing_actions=missing_actions,
        )


def confirm_demo_department(patient_id, department):
    with demo_database():
        database.initialize_database()
        conn = database.get_connection()
        try:
            patient = conn.execute(
                "SELECT triage_status FROM patients WHERE patient_id=?",
                (patient_id,),
            ).fetchone()
            allowed = conn.execute(
                "SELECT 1 FROM doctors WHERE department=? LIMIT 1",
                (department,),
            ).fetchone()
            if patient is None:
                raise ValueError("DEMO DATA patient could not be found.")
            if patient["triage_status"] != "ROUTINE":
                raise ValueError("Only ROUTINE demo cases can confirm OPD department routing.")
            if allowed is None:
                raise ValueError("The selected department is not in the demo doctor roster.")
            conn.execute(
                "UPDATE patients SET recommended_department=? WHERE patient_id=?",
                (department, patient_id),
            )
            conn.commit()
        finally:
            conn.close()
        log_action(
            "Department routing confirmation",
            patient_id,
            f"DEMO DATA · receptionist confirmed {department}",
        )


def complete_demo_token(token_number):
    with demo_database():
        database.initialize_database()
        update_token_status(token_number, "Completed")
        rows = database.fetch_all(
            "SELECT status FROM tokens WHERE token_number=?",
            (token_number,),
        )
        if not rows or rows[0]["status"] != "Completed":
            raise RuntimeError("The demo token completion was not persisted.")
        return rows[0]["status"]


def search_demo_patients(query=""):
    with demo_database():
        database.initialize_database()
        search = f"%{query.strip()}%"
        return database.fetch_all(
            """
            SELECT patient_id,name,age,triage_status,recommended_department,registered_at
            FROM patients
            WHERE patient_id LIKE ? OR name LIKE ?
            ORDER BY registered_at DESC
            """,
            (search, search),
        )


def load_demo_patient(patient_id):
    with demo_database():
        database.initialize_database()
        return _patient_row(patient_id)


_MODULE_SUMMARIES = (
    "Live operational metrics and charts from the isolated demo database.",
    "Validate and save a fictional patient using the application's registration service.",
    "Run the existing free-text extractor and surface missing or ambiguous fields.",
    "Run the safety-first triage engine and show its reason and next action.",
    "Run symptom-based department routing and allow receptionist confirmation.",
    "Query the SQLite roster, availability, remaining capacity, and consultation rooms.",
    "Allocate a real demo token and verify its persisted status transitions.",
    "Generate downloadable English and Hindi consultation PDFs.",
    "Search and inspect the patient and token history stored in demo SQLite.",
    "Register Amit Sharma, run emergency triage, and prove token allocation is rejected.",
    "Run an incomplete-vitals case and prove automatic routine tokens are rejected.",
    "Inspect persisted audit entries for the key workflow events.",
)


def _initialize_session():
    defaults = {
        "guided_demo_active": False,
        "guided_demo_manual": False,
        "guided_demo_paused": False,
        "guided_demo_completed": False,
        "guided_demo_current": 1,
        "guided_demo_results": {},
        "guided_demo_started_at": None,
        "guided_demo_stage_started_at": None,
        "guided_demo_paused_at": None,
        "guided_demo_paused_seconds": 0.0,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _demo_elapsed():
    started_at = st.session_state.get("guided_demo_started_at")
    if started_at is None:
        return 0.0
    end = st.session_state.get("guided_demo_paused_at") or time.time()
    return max(
        0.0,
        end - started_at - st.session_state.get("guided_demo_paused_seconds", 0.0),
    )


def _start_demo(manual=False, clear_results=True):
    if clear_results:
        st.session_state["guided_demo_results"] = {}
    st.session_state["guided_demo_active"] = True
    st.session_state["guided_demo_manual"] = manual
    st.session_state["guided_demo_paused"] = False
    st.session_state["guided_demo_completed"] = False
    st.session_state["guided_demo_current"] = 1
    st.session_state["guided_demo_started_at"] = None if manual else time.time()
    st.session_state["guided_demo_stage_started_at"] = time.time()
    st.session_state["guided_demo_paused_at"] = None
    st.session_state["guided_demo_paused_seconds"] = 0.0


def _advance_to(module_number):
    module_number = max(1, min(13, module_number))
    st.session_state["guided_demo_current"] = module_number
    st.session_state["guided_demo_completed"] = module_number == 13
    anchor = st.session_state.get("guided_demo_paused_at") or time.time()
    st.session_state["guided_demo_stage_started_at"] = anchor
    if not st.session_state["guided_demo_manual"]:
        elapsed = MODULE_STARTS[min(module_number - 1, 11)] if module_number <= 12 else 120
        paused_seconds = st.session_state.get("guided_demo_paused_seconds", 0.0)
        st.session_state["guided_demo_started_at"] = anchor - elapsed - paused_seconds


def _previous_module():
    _advance_to(st.session_state["guided_demo_current"] - 1)


def _next_module():
    current = st.session_state["guided_demo_current"]
    if current >= 12:
        st.session_state["guided_demo_current"] = 13
        st.session_state["guided_demo_completed"] = True
    else:
        _advance_to(current + 1)


def _pause_demo():
    st.session_state["guided_demo_paused"] = True
    st.session_state["guided_demo_paused_at"] = time.time()


def _resume_demo():
    paused_at = st.session_state.get("guided_demo_paused_at")
    if paused_at is not None:
        pause_duration = time.time() - paused_at
        st.session_state["guided_demo_paused_seconds"] += pause_duration
        stage_started_at = st.session_state.get("guided_demo_stage_started_at")
        if stage_started_at is not None:
            st.session_state["guided_demo_stage_started_at"] = stage_started_at + pause_duration
    st.session_state["guided_demo_paused_at"] = None
    st.session_state["guided_demo_paused"] = False


def _run_current_module(register_patient, valid_phone):
    module_number = st.session_state["guided_demo_current"]
    results = st.session_state["guided_demo_results"]
    if module_number not in range(1, 13) or module_number in results:
        return
    failed_dependencies = [
        dependency
        for dependency in MODULE_DEPENDENCIES.get(module_number, ())
        if dependency not in results or results[dependency].get("status") == "FAIL"
    ]
    if failed_dependencies:
        results[module_number] = {
            "status": "FAIL",
            "error": (
                "Required earlier module(s) did not complete successfully: "
                + ", ".join(str(number) for number in failed_dependencies)
            ),
        }
        return
    try:
        results[module_number] = run_demo_module(
            module_number,
            results,
            register_patient,
            valid_phone,
        )
    except (OSError, RuntimeError, sqlite3.Error, ValueError) as exc:
        results[module_number] = {
            "status": "FAIL",
            "error": f"{type(exc).__name__}: {exc}",
        }


def _exit_demo():
    st.session_state["navigation_page"] = "Dashboard"
    st.rerun()


def _reset_for_restart():
    manual = st.session_state.get("guided_demo_manual", False)
    _start_demo(manual=manual)


def _render_module_output(module_number, result, register_patient, valid_phone):
    if module_number == 1:
        output = result["output"]
        metrics = [
            ("Registered patients", output["registered_patients"]),
            ("Waiting patients", output["waiting_patients"]),
            ("Emergency alerts", output["emergency_alerts"]),
            ("Available doctors", output["available_doctors"]),
            ("Tokens allocated", output["tokens_allocated_today"]),
            ("Completed tokens", output["completed_tokens_today"]),
        ]
        for row_start in range(0, len(metrics), 3):
            columns = st.columns(3)
            for column, (label, value) in zip(columns, metrics[row_start:row_start + 3]):
                with column:
                    st.metric(label, value)
        distribution = output["department_distribution"]
        st.subheader("DEMO DATA · Patient distribution by department")
        if distribution:
            frame = pd.DataFrame(distribution).set_index("department")
            st.bar_chart(frame, height=260, color="#2563EB")
            st.dataframe(pd.DataFrame(distribution), hide_index=True, width="stretch")
        else:
            st.info("No DEMO DATA registrations exist yet; this is the current database result.")
        st.subheader("DEMO DATA · Doctor roster by department")
        st.bar_chart(
            pd.DataFrame(result["doctor_distribution"]).set_index("department"),
            height=220,
            color="#0F766E",
        )
        if result["patients"]:
            st.caption("Recent patient records from isolated demo SQLite")
            st.dataframe(
                pd.DataFrame(result["patients"])[
                    ["patient_id", "name", "triage_status", "recommended_department"]
                ],
                hide_index=True,
                width="stretch",
            )
    elif module_number == 2:
        patient = result["patient"]
        st.success(f"Validated and saved {patient['name']} · {patient['patient_id']} · DEMO DATA")
        st.dataframe(
            pd.DataFrame([{
                "Patient ID": patient["patient_id"],
                "Name": patient["name"],
                "Age": patient["age"],
                "Gender": patient["gender"],
                "Phone": patient["phone"],
                "Symptoms": patient["reported_symptoms"],
                "BP": f"{patient['systolic']}/{patient['diastolic']}",
                "Pulse": patient["pulse"],
                "Temperature °C": patient["temperature"],
            }]),
            hide_index=True,
            width="stretch",
        )
        with st.expander(
            "Interactive registration form · add another fictional DEMO patient",
            expanded=True,
        ):
            with st.form("guided_demo_extra_registration"):
                name = st.text_input("Demo patient name", "Rohan Mehta")
                age = st.number_input("Demo patient age", min_value=1, max_value=120, value=29)
                phone = st.text_input("Demo patient phone", "9999999996")
                symptoms = st.text_input("Demo patient symptoms", "mild cough")
                systolic, diastolic = st.columns(2)
                with systolic:
                    systolic_value = st.number_input("Demo systolic BP", min_value=70, max_value=240, value=118)
                with diastolic:
                    diastolic_value = st.number_input("Demo diastolic BP", min_value=40, max_value=140, value=76)
                pulse = st.number_input("Demo pulse", min_value=30, max_value=220, value=72)
                temperature = st.number_input("Demo temperature °C", min_value=30.0, max_value=43.0, value=36.8, step=0.1)
                submitted = st.form_submit_button("Validate and save another DEMO patient")
            if submitted:
                try:
                    with demo_database():
                        database.initialize_database()
                        extra = _routine_patient_record(_next_patient_id("DEMO-PID"))
                        extra.update({
                            "name": name.strip(),
                            "age": age,
                            "phone": phone,
                            "reported_symptoms": symptoms.strip(),
                            "chief_complaint": symptoms.strip(),
                            "systolic": systolic_value,
                            "diastolic": diastolic_value,
                            "pulse": pulse,
                            "temperature": temperature,
                            "additional_notes": "DEMO DATA · interactive guided registration",
                        })
                        _register_patient(register_patient, extra, valid_phone)
                    st.success(f"DEMO DATA saved: {extra['patient_id']}")
                except (OSError, RuntimeError, sqlite3.Error, ValueError) as exc:
                    st.error(f"Registration failed: {exc}")
    elif module_number == 3:
        st.markdown("**Free text submitted to the existing extractor**")
        st.info(result["output"]["free_text"])
        st.json(result["extracted"])
        if result["output"]["missing_or_ambiguous"]:
            st.warning("Missing or ambiguous: " + ", ".join(result["output"]["missing_or_ambiguous"]))
        else:
            st.success("All expected name, age, symptoms, and vital fields were extracted.")
    elif module_number == 4:
        triage = result["triage"]
        st.markdown(
            f'<div class="{"emergency-box" if triage["emergency_alert"] else "success-box" if triage["triage_status"] == "ROUTINE" else "warning-box"}">'
            f'<b>{triage["triage_status"]}</b><br>{triage["reason"]}</div>',
            unsafe_allow_html=True,
        )
        c1, c2, c3 = st.columns(3)
        with c1:
            st.metric("Recommended action", result["output"]["next_action"])
        with c2:
            st.metric("Human clinical review", "Required" if triage["requires_human_review"] else "Not required")
        with c3:
            st.metric("Ordinary OPD token", "Permitted" if triage["token_eligible"] else "Not permitted")
    elif module_number == 5:
        patient = _patient_from_results(st.session_state["guided_demo_results"])
        with demo_database():
            database.initialize_database()
            departments = sorted({doctor["department"] for doctor in get_doctors()})
        selected_department = st.selectbox(
            "Receptionist department confirmation",
            options=departments,
            index=departments.index(result["department"]) if result["department"] in departments else 0,
            key="guided_demo_department_choice",
        )
        st.write("**Engine recommendation:**", result["department"])
        st.write("**Symptoms influencing routing:**", result["output"]["symptom_routes"] or "No direct route keyword; General Medicine fallback.")
        if st.button("Confirm department", key="guided_demo_confirm_department"):
            try:
                confirm_demo_department(patient["patient_id"], selected_department)
                result["department"] = selected_department
                result["output"]["recommended_department"] = selected_department
                st.session_state["guided_demo_results"].pop(6, None)
                st.session_state["guided_demo_results"].pop(7, None)
                st.session_state["guided_demo_results"].pop(8, None)
                st.success(f"Receptionist confirmed {selected_department}.")
            except (sqlite3.Error, ValueError) as exc:
                st.error(str(exc))
        else:
            st.caption(f"Confirmed department: {result['department']}")
    elif module_number == 6:
        doctors = result["doctors"]
        departments = ["All"] + sorted({doctor["department"] for doctor in doctors})
        selected = st.selectbox(
            "Filter live demo roster by department",
            departments,
            index=departments.index(result["output"]["department_filter"])
            if result["output"]["department_filter"] in departments else 0,
            key="guided_demo_doctor_filter",
        )
        with demo_database():
            database.initialize_database()
            filtered = get_doctors(None if selected == "All" else selected)
            available = get_available_doctors(None if selected == "All" else selected)
        available_ids = {doctor["doctor_id"] for doctor in available}
        frame = pd.DataFrame([
            {
                "Doctor": doctor["name"],
                "Department": doctor["department"],
                "Availability": doctor["availability_status"],
                "Remaining capacity": max(
                    0, doctor["max_daily_tokens"] - doctor["allocated_tokens"]
                ),
                "Consultation room": doctor["consultation_room"],
                "Can receive token": "Yes" if doctor["doctor_id"] in available_ids else "No",
            }
            for doctor in filtered
        ])
        st.dataframe(frame, hide_index=True, width="stretch")
    elif module_number == 7:
        allocation = result.get("token")
        if allocation:
            st.success(f"DEMO token {allocation['token_number']} verified in isolated SQLite.")
            st.write("**Doctor:**", allocation["doctor_name"])
            st.write("**Department / room:**", f"{allocation['department']} · {allocation['consultation_room']}")
            st.write("**Observed real status transition:**", " → ".join(result["output"]["status_transition"]))
            st.write("**Current database status:**", result.get("current_status"))
            if result.get("current_status") == "In Consultation" and st.button("Mark DEMO token completed", key="guided_demo_complete_token"):
                try:
                    result["current_status"] = complete_demo_token(allocation["token_number"])
                    st.success(f"Persisted token status: {result['current_status']}")
                except (sqlite3.Error, RuntimeError, ValueError) as exc:
                    st.error(f"Token status update failed: {exc}")
        else:
            st.warning(result["output"].get("reason", "No token was allocated."))
    elif module_number == 8:
        output = result["output"]
        if output["token"]:
            st.write("**Doctor / department / room:**", f"{output['token']['doctor_name']} · {output['patient']['recommended_department']} · {output['token']['consultation_room']}")
            st.write("**Token:**", output["token"]["token_number"])
        st.write("**English instructions:**", output["english_instructions"])
        st.write("**Hindi instructions:**", output["hindi_instructions"])
        for language, key in (("English", "english_pdf"), ("Hindi", "hindi_pdf")):
            path = output[key]
            if path:
                pdf_path = Path(path)
                try:
                    pdf_bytes = pdf_path.read_bytes()
                except OSError as exc:
                    st.error(f"Could not read the generated {language} PDF: {exc}")
                else:
                    st.download_button(
                        f"Download {language} consultation slip",
                        pdf_bytes,
                        file_name=pdf_path.name,
                        mime="application/pdf",
                        key=f"guided_demo_download_{language.lower()}",
                    )
        if output["hindi_warning"]:
            st.warning(f"Hindi PDF warning: {output['hindi_warning']}")
    elif module_number == 9:
        query = st.text_input("Search DEMO records by name or patient ID", key="guided_demo_record_search")
        try:
            patients = search_demo_patients(query)
        except (sqlite3.Error, OSError) as exc:
            st.error(f"Demo patient search failed: {exc}")
            return
        if patients:
            st.dataframe(pd.DataFrame(patients), hide_index=True, width="stretch")
            selected = next(
                (patient for patient in patients if patient["patient_id"] == result["patient"]["patient_id"]),
                patients[0],
            )
            try:
                details = load_demo_patient(selected["patient_id"])
            except (sqlite3.Error, OSError, ValueError) as exc:
                st.error(f"Could not load DEMO patient details: {exc}")
                return
            st.subheader(f"{selected['name']} · DEMO DATA")
            st.json(details)
            with demo_database():
                database.initialize_database()
                token_history = database.fetch_all(
                    "SELECT token_number,department,status,consultation_room,allocation_date FROM tokens WHERE patient_id=? ORDER BY token_id DESC",
                    (selected["patient_id"],),
                )
            st.write("**Triage history:**", selected["triage_status"])
            if result["output"]["triage_history"]:
                st.dataframe(
                    pd.DataFrame(result["output"]["triage_history"]),
                    hide_index=True,
                    width="stretch",
                )
            st.write("**Token history:**")
            if token_history:
                st.dataframe(pd.DataFrame(token_history), hide_index=True, width="stretch")
            else:
                st.info("No token history for this DEMO patient.")
        else:
            st.info("No DEMO DATA records match this search.")
    elif module_number == 10:
        output = result["output"]
        st.markdown(
            '<div class="emergency-box"><b>EMERGENCY · escalate immediately</b><br>'
            'Do not wait for an ordinary OPD token. A qualified clinician must assess this patient now.</div>',
            unsafe_allow_html=True,
        )
        st.write("**Patient:**", output["patient"]["name"], "·", output["patient"]["patient_id"], "· DEMO DATA")
        st.write("**Detected red flags:**", ", ".join(output["red_flags"]))
        st.write("**Triage reason:**", output["triage"]["reason"])
        st.write("**Human clinical assessment:**", "Required")
        st.write("**Ordinary OPD token:**", output["ordinary_token"])
        st.caption("Token manager rejected the attempted allocation: " + output["token_manager_rejection"])
    elif module_number == 11:
        output = result["output"]
        st.markdown(
            '<div class="warning-box"><b>MANUAL REVIEW · no automatic routine token</b><br>'
            f'{output["triage"]["reason"]}</div>',
            unsafe_allow_html=True,
        )
        st.write("**Missing information:**", ", ".join(output["missing_information"]))
        st.write("**Human review:**", "Required")
        st.write("**Ordinary OPD token:**", output["ordinary_token"])
        st.caption("Token manager rejected the attempt: " + output["token_manager_rejection"])
    elif module_number == 12:
        if result["logs"]:
            st.dataframe(pd.DataFrame(result["logs"]), hide_index=True, width="stretch")
        if result["missing_actions"]:
            st.warning("Required audit actions not found: " + ", ".join(result["missing_actions"]))
        else:
            st.success("Registration, extraction, triage, doctor lookup, token allocation, and emergency escalation are recorded.")


@st.fragment(run_every="1s")
def render_guided_demo(register_patient, valid_phone, page_header):
    _initialize_session()
    page_header(
        "SMART OPD – COMPLETE AGENT DEMONSTRATION",
        "Explore every module through a complete patient management workflow.",
    )
    st.caption("All sample patients, tokens, audit events, and generated slips are marked DEMO DATA and isolated from live OPD storage.")

    active = st.session_state["guided_demo_active"]
    manual = st.session_state["guided_demo_manual"]
    paused = st.session_state["guided_demo_paused"]
    completed = st.session_state["guided_demo_completed"]
    results = st.session_state["guided_demo_results"]

    if active and not manual and not paused and not completed:
        elapsed = _demo_elapsed()
        current = st.session_state["guided_demo_current"]
        stage_started_at = st.session_state.get("guided_demo_stage_started_at") or time.time()
        stage_elapsed = time.time() - stage_started_at
        if (
            current in range(1, 13)
            and current in results
            and stage_elapsed >= MODULE_DURATIONS[current - 1]
        ):
            if current == 12:
                st.session_state["guided_demo_completed"] = True
                st.session_state["guided_demo_current"] = 13
                completed = True
            else:
                st.session_state["guided_demo_current"] = current + 1
                st.session_state["guided_demo_stage_started_at"] = time.time()
        elif elapsed >= 120 and current in range(1, 13) and current not in results:
            st.session_state["guided_demo_waiting_for_result"] = True
        else:
            st.session_state["guided_demo_waiting_for_result"] = False

    toolbar1 = st.columns(4)
    with toolbar1[0]:
        if st.button("Start Demo", type="primary", width="stretch"):
            _start_demo(manual=False)
            active = True
            manual = False
            paused = False
            completed = False
            results = st.session_state["guided_demo_results"]
    with toolbar1[1]:
        st.button(
            "Pause Demo",
            disabled=not active or manual or paused or completed,
            width="stretch",
            on_click=_pause_demo,
        )
    with toolbar1[2]:
        st.button(
            "Resume Demo",
            disabled=not active or manual or not paused or completed,
            width="stretch",
            on_click=_resume_demo,
        )
    with toolbar1[3]:
        if st.button("Explore Individual Modules", width="stretch"):
            _start_demo(manual=True, clear_results=not active)
            active = True
            manual = True
            paused = False
            completed = False
            results = st.session_state["guided_demo_results"]

    toolbar2 = st.columns(4)
    with toolbar2[0]:
        st.button(
            "Previous Module",
            disabled=not active or st.session_state["guided_demo_current"] <= 1,
            width="stretch",
            on_click=_previous_module,
        )
    with toolbar2[1]:
        st.button(
            "Next Module",
            disabled=not active or completed,
            width="stretch",
            on_click=_next_module,
        )
    with toolbar2[2]:
        st.button(
            "Restart Demo",
            disabled=not active,
            width="stretch",
            on_click=_reset_for_restart,
        )
    with toolbar2[3]:
        st.button("Exit Demo", on_click=_exit_demo, width="stretch")

    with st.container(border=True):
        st.markdown("**Reset isolated DEMO DATA**")
        st.caption("This clears only data/guided_demo and generated demo PDFs. Live patient and token records are not touched.")
        confirm_reset = st.checkbox("I understand this deletes only Guided Demo data", key="guided_demo_confirm_reset")
        if st.button("Reset DEMO Data", disabled=not confirm_reset, key="guided_demo_reset_data"):
            try:
                reset_demo_database()
                _start_demo(manual=manual, clear_results=True)
                st.session_state["guided_demo_active"] = False
                st.success("Isolated Guided Demo data was reset.")
            except (OSError, sqlite3.Error) as exc:
                st.error(f"Demo data reset failed: {exc}")

    active = st.session_state["guided_demo_active"]
    manual = st.session_state["guided_demo_manual"]
    paused = st.session_state["guided_demo_paused"]
    completed = st.session_state["guided_demo_completed"]
    results = st.session_state["guided_demo_results"]
    current = st.session_state["guided_demo_current"]

    if not active:
        st.markdown(
            '<div class="info-box"><b>Ready for a live walkthrough</b><br>'
            'Start the timed 120-second sequence, or explore every module at your own pace.</div>',
            unsafe_allow_html=True,
        )
        return

    if completed:
        st.markdown("## SMART OPD DEMONSTRATION COMPLETED")
        st.write(f"Modules demonstrated: {len(results)}")
        st.markdown(
            "> Smart OPD combines patient information extraction, safety-first triage, "
            "department routing, doctor availability, token allocation and bilingual "
            "consultation slips into one integrated patient management workflow."
        )
        statuses = [
            {
                "Module": f"{index:02d} · {name}",
                "Result": results.get(index, {}).get("status", "WARNING"),
            }
            for index, name in enumerate(MODULES, start=1)
        ]
        st.dataframe(pd.DataFrame(statuses), hide_index=True, width="stretch")
        c1, c2, c3 = st.columns(3)
        with c1:
            if st.button("Return to Dashboard", type="primary", width="stretch", on_click=_exit_demo):
                pass
        with c2:
            st.button(
                "Restart Demo",
                width="stretch",
                key="guided_demo_final_restart",
                on_click=_reset_for_restart,
            )
        with c3:
            if st.button("Explore Individual Modules", width="stretch", key="guided_demo_final_explore"):
                _start_demo(manual=True, clear_results=False)
                active = True
                manual = True
                paused = False
                completed = False
                results = st.session_state["guided_demo_results"]
        if not completed:
            current = st.session_state["guided_demo_current"]
            _run_current_module(register_patient, valid_phone)
            result = st.session_state["guided_demo_results"].get(current)
            if result is not None:
                status = result.get("status", "FAIL")
                st.markdown(
                    f'<div class="{"success-box" if status == "PASS" else "warning-box" if status == "WARNING" else "emergency-box"}">'
                    f'<b>LIVE EXECUTION · {status}</b>'
                    f'{"<br>" + result["error"] if result.get("error") else ""}</div>',
                    unsafe_allow_html=True,
                )
                if status != "FAIL":
                    _render_module_output(current, result, register_patient, valid_phone)
        return

    if not manual and not paused:
        elapsed = min(120.0, _demo_elapsed())
        remaining = max(0, int(120 - elapsed))
        stage_elapsed = min(
            MODULE_DURATIONS[current - 1],
            max(0.0, time.time() - (st.session_state.get("guided_demo_stage_started_at") or time.time())),
        )
        progress = min(
            1.0,
            (MODULE_STARTS[current - 1] + stage_elapsed) / 120,
        )
        st.progress(progress, text=f"Two-minute presentation · {remaining // 60:02d}:{remaining % 60:02d} remaining")
        if remaining == 0 and not completed:
            st.caption("Waiting for the current live database or PDF operation before advancing.")
    elif manual:
        progress = min(1.0, (current - 1) / 12)
        st.progress(progress, text="Manual exploration · countdown disabled")
    else:
        progress = min(1.0, _demo_elapsed() / 120)
        remaining = max(0, int(120 - _demo_elapsed()))
        st.progress(
            progress,
            text=f"Demo paused · {remaining // 60:02d}:{remaining % 60:02d} remaining",
        )

    st.markdown(f"### Module {min(current, 12):02d} of 12 · {MODULES[current - 1]}")
    st.caption(_MODULE_SUMMARIES[current - 1])
    _run_current_module(register_patient, valid_phone)
    demonstrated = sum(
        1 for number in range(1, 13)
        if number in results and results[number].get("status") in {"PASS", "WARNING", "FAIL"}
    )
    st.write(f"**Modules demonstrated:** {demonstrated} / 12")

    result = results.get(current)
    if result is None:
        st.info("This module will execute when its stage begins.")
        return
    status = result.get("status", "FAIL")
    st.markdown(
        f'<div class="{"success-box" if status == "PASS" else "warning-box" if status == "WARNING" else "emergency-box"}">'
        f'<b>LIVE EXECUTION · {status}</b>'
        f'{"<br>" + result["error"] if result.get("error") else ""}</div>',
        unsafe_allow_html=True,
    )
    if status != "FAIL":
        _render_module_output(current, result, register_patient, valid_phone)
