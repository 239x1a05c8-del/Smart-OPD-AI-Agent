from datetime import datetime
from database import get_connection


def log_action(action, patient_id=None, details=None):
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO audit_logs(action,patient_id,details,timestamp) VALUES(?,?,?,?)",
            (action, patient_id, details, datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
    finally:
        conn.close()
