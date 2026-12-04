from datetime import date

from database import get_connection, fetch_all


def get_doctors(department=None):
    today = date.today().isoformat()
    query = """
        SELECT d.doctor_id,d.name,d.department,d.availability_status,
               d.max_daily_tokens,d.consultation_room,d.fictional,
               (SELECT COUNT(*) FROM tokens t
                WHERE t.doctor_id=d.doctor_id AND t.allocation_date=?
                  AND t.status!='Cancelled') AS allocated_tokens
        FROM doctors d
    """
    params = [today]
    if department:
        query += " WHERE d.department=?"
        params.append(department)
    query += " ORDER BY d.department,d.name"
    return fetch_all(query, params)


def get_available_doctors(department=None):
    today = date.today().isoformat()
    query = """
        SELECT d.doctor_id,d.name,d.department,d.availability_status,
               d.max_daily_tokens,d.consultation_room,d.fictional,
               (SELECT COUNT(*) FROM tokens t
                WHERE t.doctor_id=d.doctor_id AND t.allocation_date=?
                  AND t.status!='Cancelled') AS allocated_tokens
        FROM doctors d
        WHERE d.availability_status='Available'
          AND (SELECT COUNT(*) FROM tokens t
               WHERE t.doctor_id=d.doctor_id AND t.allocation_date=?
                 AND t.status!='Cancelled') < d.max_daily_tokens
    """
    params = [today, today]
    if department:
        query += " AND d.department=?"
        params.append(department)
    query += " ORDER BY d.department,d.name"
    return fetch_all(query, params)


def set_availability(doctor_id, status):
    if status not in {"Available", "Unavailable"}:
        raise ValueError("Availability must be Available or Unavailable.")
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE doctors SET availability_status=? WHERE doctor_id=?",
            (status, doctor_id),
        )
        if cur.rowcount == 0:
            raise ValueError("Doctor could not be found.")
        conn.commit()
    finally:
        conn.close()
