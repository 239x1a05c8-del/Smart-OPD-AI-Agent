import sqlite3
from datetime import datetime
import json
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from config import DB_PATH, DATA_DIR

_database_scope = ContextVar("smart_opd_database_scope", default=None)


@contextmanager
def using_database(db_path, data_dir):
    token = _database_scope.set((Path(db_path), Path(data_dir)))
    try:
        yield
    finally:
        _database_scope.reset(token)


def get_connection():
    scope = _database_scope.get()
    db_path, data_dir = scope if scope else (DB_PATH, DATA_DIR)
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def initialize_database():
    scope = _database_scope.get()
    data_dir = scope[1] if scope else DATA_DIR
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = get_connection()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS patients (
        patient_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        age INTEGER,
        gender TEXT,
        phone TEXT,
        preferred_language TEXT,
        chief_complaint TEXT,
        reported_symptoms TEXT,
        systolic INTEGER,
        diastolic INTEGER,
        pulse INTEGER,
        temperature REAL,
        additional_notes TEXT,
        triage_status TEXT,
        recommended_department TEXT,
        requires_human_review INTEGER DEFAULT 0,
        emergency_alert INTEGER DEFAULT 0,
        registered_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS doctors (
        doctor_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        department TEXT NOT NULL,
        availability_status TEXT NOT NULL DEFAULT 'Available',
        max_daily_tokens INTEGER NOT NULL,
        allocated_tokens INTEGER NOT NULL DEFAULT 0,
        consultation_room TEXT,
        fictional INTEGER DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS tokens (
        token_id INTEGER PRIMARY KEY AUTOINCREMENT,
        token_number TEXT UNIQUE NOT NULL,
        patient_id TEXT NOT NULL,
        doctor_id TEXT,
        department TEXT,
        status TEXT NOT NULL,
        allocation_date TEXT NOT NULL,
        allocation_time TEXT NOT NULL,
        consultation_room TEXT,
        FOREIGN KEY(patient_id) REFERENCES patients(patient_id),
        FOREIGN KEY(doctor_id) REFERENCES doctors(doctor_id)
    );
    CREATE TABLE IF NOT EXISTS audit_logs (
        log_id INTEGER PRIMARY KEY AUTOINCREMENT,
        action TEXT NOT NULL,
        patient_id TEXT,
        details TEXT,
        timestamp TEXT NOT NULL
    );
    """)
    seed_doctors(conn, data_dir)
    reconcile_daily_allocations(conn)
    conn.commit()
    conn.close()


def reconcile_daily_allocations(conn):
    today = datetime.now().strftime("%Y-%m-%d")
    conn.execute("UPDATE doctors SET allocated_tokens=0")
    conn.execute("""
        UPDATE doctors
        SET allocated_tokens=(
            SELECT COUNT(*) FROM tokens
            WHERE tokens.doctor_id=doctors.doctor_id
              AND tokens.allocation_date=?
              AND tokens.status!='Cancelled'
        )
    """, (today,))


def seed_doctors(conn, data_dir=None):
    doctors_path = (data_dir or DATA_DIR) / "doctors.json"
    if doctors_path.exists():
        doctors = json.loads(doctors_path.read_text(encoding="utf-8"))
    else:
        doctors = [
            {"doctor_id":"D001","name":"Dr. A. Sharma","department":"General Medicine","availability_status":"Available","max_daily_tokens":30,"allocated_tokens":0,"consultation_room":"GM-101"},
            {"doctor_id":"D002","name":"Dr. N. Kapoor","department":"Cardiology","availability_status":"Available","max_daily_tokens":20,"allocated_tokens":0,"consultation_room":"CARD-201"},
            {"doctor_id":"D003","name":"Dr. R. Menon","department":"Neurology","availability_status":"Available","max_daily_tokens":18,"allocated_tokens":0,"consultation_room":"NEU-301"},
            {"doctor_id":"D004","name":"Dr. S. Iyer","department":"Orthopedics","availability_status":"Available","max_daily_tokens":24,"allocated_tokens":0,"consultation_room":"ORTH-401"},
            {"doctor_id":"D005","name":"Dr. M. Desai","department":"Dermatology","availability_status":"Available","max_daily_tokens":22,"allocated_tokens":0,"consultation_room":"DERM-501"},
            {"doctor_id":"D006","name":"Dr. P. Joshi","department":"Pediatrics","availability_status":"Available","max_daily_tokens":28,"allocated_tokens":0,"consultation_room":"PED-601"},
            {"doctor_id":"D007","name":"Dr. K. Rao","department":"ENT","availability_status":"Available","max_daily_tokens":24,"allocated_tokens":0,"consultation_room":"ENT-701"},
            {"doctor_id":"D008","name":"Dr. V. Singh","department":"Pulmonology","availability_status":"Available","max_daily_tokens":20,"allocated_tokens":0,"consultation_room":"PULM-801"},
            {"doctor_id":"D009","name":"Dr. T. Batra","department":"General Medicine","availability_status":"Unavailable","max_daily_tokens":20,"allocated_tokens":0,"consultation_room":"GM-102"},
            {"doctor_id":"D010","name":"Dr. L. Verma","department":"Emergency Department","availability_status":"Available","max_daily_tokens":40,"allocated_tokens":0,"consultation_room":"ER-001"},
        ]
        doctors_path.write_text(json.dumps(doctors, indent=2), encoding="utf-8")
    for d in doctors:
        conn.execute("""
            INSERT OR IGNORE INTO doctors
            (doctor_id,name,department,availability_status,max_daily_tokens,allocated_tokens,consultation_room,fictional)
            VALUES (:doctor_id,:name,:department,:availability_status,:max_daily_tokens,:allocated_tokens,:consultation_room,1)
        """, d)


def fetch_all(query, params=()):
    conn = get_connection()
    try:
        return [dict(row) for row in conn.execute(query, params).fetchall()]
    finally:
        conn.close()


def execute(query, params=()):
    conn = get_connection()
    try:
        conn.execute("BEGIN")
        cur = conn.execute(query, params)
        conn.commit()
        return cur.lastrowid
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
