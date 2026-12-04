from datetime import datetime
from database import get_connection
from audit_logger import log_action


def allocate_token(patient_id, doctor_id, department, triage_status):
    if triage_status != "ROUTINE":
        raise ValueError("Ordinary OPD tokens can only be allocated for routine patients.")

    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        now = datetime.now()
        patient = conn.execute(
            "SELECT triage_status,recommended_department FROM patients WHERE patient_id=?",
            (patient_id,),
        ).fetchone()
        if patient is None:
            raise ValueError("Patient could not be found.")
        if patient["triage_status"] != "ROUTINE":
            raise ValueError("Only patients recorded as ROUTINE are eligible for ordinary tokens.")
        if patient["recommended_department"] != department:
            raise ValueError("Selected department does not match the patient's recorded department.")
        active_token = conn.execute(
            """
            SELECT 1 FROM tokens
            WHERE patient_id=? AND allocation_date=? AND status!='Cancelled'
            LIMIT 1
            """,
            (patient_id, now.strftime("%Y-%m-%d")),
        ).fetchone()
        if active_token:
            raise ValueError("This patient already has an active token.")

        doctor = conn.execute(
            "SELECT * FROM doctors WHERE doctor_id=?", (doctor_id,)
        ).fetchone()
        if doctor is None:
            raise ValueError("Selected doctor could not be found.")
        if doctor["department"] != department:
            raise ValueError("Selected doctor does not belong to the assigned department.")
        if doctor["availability_status"] != "Available":
            raise ValueError("Selected doctor is unavailable.")
        allocation_date = now.strftime("%Y-%m-%d")
        allocated_count = conn.execute(
            """
            SELECT COUNT(*) FROM tokens
            WHERE doctor_id=? AND allocation_date=? AND status!='Cancelled'
            """,
            (doctor_id, allocation_date),
        ).fetchone()[0]
        if allocated_count >= doctor["max_daily_tokens"]:
            raise ValueError("Selected doctor has reached daily token capacity.")

        date_text = now.strftime("%Y%m%d")
        prefix = f"OPD-{date_text}-"
        row = conn.execute(
            """
            SELECT COALESCE(MAX(CAST(substr(token_number, ?) AS INTEGER)), 0) AS max_number
            FROM tokens
            WHERE allocation_date=? AND token_number LIKE ?
            """,
            (len(prefix) + 1, now.strftime("%Y-%m-%d"), f"{prefix}%"),
        ).fetchone()
        token_number = f"{prefix}{row['max_number'] + 1:03d}"

        if conn.execute("SELECT 1 FROM tokens WHERE token_number=?", (token_number,)).fetchone():
            raise RuntimeError("A duplicate token number was detected.")

        cur = conn.execute("""
            INSERT INTO tokens(token_number,patient_id,doctor_id,department,status,
                               allocation_date,allocation_time,consultation_room)
            VALUES(?,?,?,?,?,?,?,?)
        """, (
            token_number, patient_id, doctor_id, department, "Waiting",
            allocation_date, now.strftime("%H:%M:%S"),
            doctor["consultation_room"],
        ))
        conn.execute(
            "UPDATE doctors SET allocated_tokens=? WHERE doctor_id=?",
            (allocated_count + 1, doctor_id),
        )
        conn.commit()
        token_result = {
            "token_id": cur.lastrowid,
            "token_number": token_number,
            "doctor_name": doctor["name"],
            "department": department,
            "consultation_room": doctor["consultation_room"],
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    log_action("Token allocation", patient_id, f"doctor={doctor_id};token={token_number}")
    return token_result


def update_token_status(token_number, status):
    transitions = {
        "Waiting": {"In Consultation", "Completed", "Cancelled"},
        "In Consultation": {"Completed", "Cancelled"},
        "Completed": set(),
        "Cancelled": set(),
    }
    if status not in transitions:
        raise ValueError("Invalid token status.")
    conn = get_connection()
    log_action_type = None
    patient_id = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        token = conn.execute(
            "SELECT * FROM tokens WHERE token_number=?", (token_number,)
        ).fetchone()
        if token is None:
            raise ValueError("Token could not be found.")
        if status == token["status"]:
            conn.commit()
            return
        if status not in transitions.get(token["status"], set()):
            raise ValueError(
                f"Token cannot transition from {token['status']} to {status}."
            )
        conn.execute("UPDATE tokens SET status=? WHERE token_number=?", (status, token_number))
        if status == "Cancelled" and token["doctor_id"]:
            allocated_count = conn.execute(
                """
                SELECT COUNT(*) FROM tokens
                WHERE doctor_id=? AND allocation_date=? AND status!='Cancelled'
                """,
                (token["doctor_id"], token["allocation_date"]),
            ).fetchone()[0]
            conn.execute(
                "UPDATE doctors SET allocated_tokens=? WHERE doctor_id=?",
                (allocated_count, token["doctor_id"]),
            )
            log_action_type = "Token cancellation"
            patient_id = token["patient_id"]
        if status == "Completed":
            log_action_type = "Consultation completion"
            patient_id = token["patient_id"]
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    if log_action_type:
        log_action(log_action_type, patient_id, f"token={token_number}")
