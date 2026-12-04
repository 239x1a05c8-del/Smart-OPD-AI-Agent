import streamlit as st
import pandas as pd
from datetime import datetime, date
import re
import base64
from pathlib import Path

from database import initialize_database, get_connection, fetch_all
from symptom_extractor import extract_patient_info
from triage_agent import assess_patient
from department_router import recommend_department
from doctor_database import get_doctors, get_available_doctors, set_availability
from token_manager import allocate_token, update_token_status
from consultation_slip import generate_slip_pdf
from audit_logger import log_action
from guided_demo import render_guided_demo

st.set_page_config(
    page_title="Smart OPD",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded",
)

initialize_database()

st.markdown("""
<style>
[data-testid="stToolbar"] [data-testid="stMainMenu"],
[data-testid="stToolbar"] [data-testid="stToolbarActions"],
[data-testid="stDecoration"] {display:none;}
[data-testid="stStatusWidget"] {display:none;}
.stApp {background:#F4F7FB;font-family:"Segoe UI",Inter,Arial,sans-serif;}
.block-container {max-width:1450px;padding:2rem 2.25rem 3rem;}
[data-testid="stMainBlockContainer"] {padding-top:2rem!important;overflow:visible;}
[data-testid="stSidebar"] {background:linear-gradient(180deg,#FFFFFF 0%,#F3F8FC 100%);
border-right:1px solid #E7EEF6;}
[data-testid="stSidebar"] [role="radiogroup"] {gap:4px;}
[data-testid="stSidebar"] [role="radio"] {border-radius:11px;padding:9px 11px;font-weight:650;}
[data-testid="stSidebar"] [role="radio"]:hover {background:#EFF6FF;}
.metric-card {background:white;border:1px solid #E5EEF7;border-radius:16px;padding:16px 18px;
min-height:112px;box-shadow:0 8px 24px rgba(34,76,119,.055);position:relative;overflow:hidden;}
.metric-card:before {content:"";position:absolute;left:0;top:0;bottom:0;width:4px;
background:linear-gradient(180deg,#2563EB,#38BDF8);}
.metric-label {color:#64748B;font-size:.78rem;font-weight:700;text-transform:uppercase;
letter-spacing:.04em;}
.metric-value {color:#112A46;font-size:1.75rem;font-weight:800;margin-top:8px;}
.emergency-box {background:#FFF1F2;border:1px solid #FECACA;border-left:5px solid #DC2626;
border-radius:12px;padding:16px;color:#991B1B;}
.success-box {background:#ECFDF5;border:1px solid #A7F3D0;border-left:5px solid #10B981;
border-radius:12px;padding:16px;color:#065F46;}
.info-box {background:#EFF6FF;border:1px solid #BFDBFE;border-left:5px solid #2563EB;
border-radius:12px;padding:16px;color:#1E3A8A;}
.warning-box {background:#FFFBEB;border:1px solid #FDE68A;border-left:5px solid #D97706;
border-radius:12px;padding:16px;color:#92400E;}
h1,h2,h3 {color:#153554!important;}
.page-header {display:flex;align-items:flex-end;justify-content:space-between;margin:.15rem 0 1.25rem;}
.page-title {font-size:2rem;line-height:1.1;font-weight:800;color:#153554;letter-spacing:-.02em;}
.page-subtitle {color:#718096;font-size:.92rem;margin-top:.45rem;}
.live-pill {display:inline-flex;align-items:center;gap:7px;background:#ECFDF5;color:#047857;
border:1px solid #A7F3D0;border-radius:999px;padding:.42rem .72rem;font-size:.78rem;font-weight:800;}
.live-dot {width:7px;height:7px;border-radius:50%;background:#10B981;box-shadow:0 0 0 4px #D1FAE5;}
.stButton>button {border-radius:10px!important;font-weight:700!important;padding:.58rem 1rem!important;
box-shadow:0 4px 12px rgba(37,99,235,.08);}
[data-testid="stDataFrame"] {border:1px solid #E5EEF7;border-radius:12px;
max-width:100%;overflow-x:auto;overflow-y:hidden;box-sizing:border-box;}
[data-testid="stVegaLiteChart"] {max-width:100%;overflow-x:auto;overflow-y:hidden;}
[data-testid="stTextInput"] input,[data-testid="stNumberInput"] input,
[data-testid="stTextArea"] textarea,[data-testid="stSelectbox"]>div>div {
border-radius:10px!important;border-color:#CBD9E8!important;}
.stAlert {border-radius:11px!important;}
@media (max-width:900px) {
.block-container {padding:1.25rem!important;}
[data-testid="stMainBlockContainer"] {padding-top:1.25rem!important;}
.metric-card {min-height:92px;}
.page-header {flex-direction:column;align-items:flex-start;gap:.55rem;}
}
</style>
""", unsafe_allow_html=True)


def generate_patient_id():
    today = datetime.now().strftime("%Y%m%d")
    conn = get_connection()
    sequence = conn.execute(
        """
        SELECT COALESCE(MAX(CAST(substr(patient_id,14) AS INTEGER)),0)
        FROM patients WHERE patient_id LIKE ?
        """,
        (f"PID-{today}-%",),
    ).fetchone()[0]
    conn.close()
    return f"PID-{today}-{sequence+1:04d}"


def valid_phone(phone):
    digits = re.sub(r"\D", "", phone or "")
    return len(digits) >= 10


def register_patient(record):
    conn = get_connection()
    try:
        conn.execute("BEGIN")
        conn.execute("""
            INSERT INTO patients(patient_id,name,age,gender,phone,preferred_language,
            chief_complaint,reported_symptoms,systolic,diastolic,pulse,temperature,
            additional_notes,triage_status,recommended_department,requires_human_review,
            emergency_alert,registered_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            record["patient_id"], record["name"], record["age"], record["gender"],
            record["phone"], record["preferred_language"], record["chief_complaint"],
            record["reported_symptoms"], record["systolic"], record["diastolic"],
            record["pulse"], record["temperature"], record["additional_notes"],
            record["triage_status"], record["recommended_department"],
            int(record["requires_human_review"]), int(record["emergency_alert"]),
            record["registered_at"],
        ))
        conn.commit()
        patient_id = record["patient_id"]
    except Exception as exc:
        conn.rollback()
        raise exc
    finally:
        conn.close()
    log_action("Patient registration", patient_id, "patient record registered")
    return True


def metric_card(label, value):
    st.markdown(
        f'<div class="metric-card"><div class="metric-label">{label}</div>'
        f'<div class="metric-value">{value}</div></div>',
        unsafe_allow_html=True,
    )


def page_header(title, subtitle, live=True):
    status = '<span class="live-pill"><span class="live-dot"></span>System live</span>' if live else ""
    st.markdown(
        f'<div class="page-header"><div><div class="page-title">{title}</div>'
        f'<div class="page-subtitle">{subtitle}</div></div>{status}</div>',
        unsafe_allow_html=True,
    )


with st.sidebar:
    st.markdown("## 🏥 SMART OPD")
    st.caption("AI-Powered Patient Triage & Smart Token Management")
    page = st.radio(
        "Navigation",
        ["Dashboard", "Register Patient", "AI Triage Agent", "Doctor Availability",
         "Token Management", "Patient Records", "Consultation Slips", "Guided Demo",
         "About the Agent"],
        label_visibility="collapsed",
        key="navigation_page",
    )
    st.divider()
    st.caption(f"📅 {datetime.now().strftime('%d %B %Y')}")
    st.caption(f"🕒 {datetime.now().strftime('%I:%M %p')}")

if st.session_state.get("_active_page") != page:
    st.session_state["_active_page"] = page
    st.html(
        """
        <script>
        const main = document.querySelector('[data-testid="stMain"]');
        if (main) main.scrollTo({top: 0, behavior: "auto"});
        </script>
        """,
        unsafe_allow_javascript=True,
    )


if page == "Dashboard":
    page_header("Dashboard", "Real-time OPD operations overview")
    today = date.today().isoformat()
    patients = fetch_all("SELECT * FROM patients")
    tokens = fetch_all("SELECT * FROM tokens")
    doctors = get_doctors()
    today_tokens = [t for t in tokens if t["allocation_date"] == today]
    waiting = sum(1 for t in today_tokens if t["status"] == "Waiting")
    emergency = sum(1 for p in patients if p["triage_status"] == "EMERGENCY")
    available = sum(1 for d in doctors if d["availability_status"] == "Available")
    completed = sum(1 for t in today_tokens if t["status"] == "Completed")
    today_count = sum(1 for p in patients if str(p["registered_at"]).startswith(today))

    c1,c2,c3 = st.columns(3)
    with c1: metric_card("Total Registered", len(patients))
    with c2: metric_card("Patients Waiting", waiting)
    with c3: metric_card("Emergency Alerts", emergency)
    c1,c2,c3 = st.columns(3)
    with c1: metric_card("Doctors Available", available)
    with c2: metric_card("Tokens Allocated Today", len(today_tokens))
    with c3: metric_card("Completed", completed)

    st.divider()
    st.subheader("Today's Operations")
    left, right = st.columns([2,1])
    with left:
        st.subheader("Recent Registrations")
        recent = fetch_all("SELECT * FROM patients ORDER BY registered_at DESC LIMIT 8")
        if recent:
            df = pd.DataFrame(recent)[["patient_id","name","age","triage_status","recommended_department","registered_at"]]
            df.columns = ["Patient ID","Name","Age","Triage","Department","Registered"]
            st.dataframe(df, width="stretch", hide_index=True)
        else:
            st.info("No patients registered yet.")
        st.subheader("Patient distribution by department")
        if patients:
            department_counts = (
                pd.Series([p["recommended_department"] or "Unassigned" for p in patients])
                .value_counts()
                .rename_axis("Department")
                .reset_index(name="Patients")
            )
            with st.container(border=True):
                st.caption("Registered patient distribution across OPD departments")
                summary_left, summary_right = st.columns(2)
                with summary_left:
                    st.metric("Departments represented", len(department_counts))
                with summary_right:
                    most_common = department_counts.iloc[0]
                    st.metric(
                        "Most common department",
                        most_common["Department"],
                        f"{most_common['Patients']} patients",
                    )
                st.bar_chart(
                    department_counts,
                    x="Department",
                    y="Patients",
                    x_label="Department",
                    y_label="Patients",
                    color="#2563EB",
                    sort="Patients",
                    height=300,
                )
        else:
            st.info("Department data will appear after registration.")
    with right:
        st.subheader("Emergency Alerts")
        emergency_patients = [p for p in patients if p["triage_status"] == "EMERGENCY"]
        if emergency_patients:
            for p in emergency_patients[:5]:
                st.markdown(f'<div class="emergency-box"><b>{p["name"]}</b><br>{p["patient_id"]}<br>Escalate immediately</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="success-box">No active emergency alerts.</div>', unsafe_allow_html=True)
        st.subheader("Today's Patient Count")
        st.metric("Registrations today", today_count)

    st.divider()
    queue = fetch_all("""
        SELECT t.token_number,p.name,t.department,d.name AS doctor_name,
               t.consultation_room,t.allocation_time,t.status
        FROM tokens t LEFT JOIN patients p ON p.patient_id=t.patient_id
        LEFT JOIN doctors d ON d.doctor_id=t.doctor_id
        WHERE t.allocation_date=? AND t.status != 'Cancelled'
        ORDER BY t.allocation_time DESC LIMIT 10
    """, (date.today().isoformat(),))
    st.subheader("Current Token Queue")
    if queue:
        queue_frame = pd.DataFrame(queue)
        queue_frame.columns = [
            "Token", "Patient", "Department", "Doctor", "Consultation Room", "Time", "Status",
        ]
        st.dataframe(queue_frame, width="stretch", hide_index=True)
    else:
        st.info("No tokens allocated today.")


elif page == "Register Patient":
    page_header("Register Patient", "Capture patient details and vital signs accurately")
    pid = generate_patient_id()
    c1,c2,c3 = st.columns(3)
    with c1:
        name = st.text_input("Full Name*")
        age = st.number_input("Age*", min_value=0, max_value=120, value=0, step=1)
        gender = st.selectbox("Gender*", ["Female","Male","Other","Prefer not to say"])
    with c2:
        phone = st.text_input("Phone Number*")
        language = st.selectbox("Preferred Language", ["English","Hindi"])
        chief = st.text_input("Chief Complaint")
    with c3:
        systolic = st.number_input("Systolic BP", min_value=0, max_value=300, value=None)
        diastolic = st.number_input("Diastolic BP", min_value=0, max_value=200, value=None)
        pulse = st.number_input("Pulse (BPM)", min_value=0, max_value=300, value=None)
        temperature = st.number_input("Temperature (°C)", min_value=0.0, max_value=45.0, value=None, step=0.1)
    symptoms = st.text_area("Reported Symptoms")
    notes = st.text_area("Additional Notes")
    st.caption(f"Generated Patient ID: **{pid}**")

    if st.button("Register Patient", type="primary", width="stretch"):
        errors = []
        if not name.strip(): errors.append("Name is required.")
        if not valid_phone(phone): errors.append("Phone number must contain at least 10 digits.")
        valid_age = age if 1 <= age <= 120 else None
        valid_systolic = systolic if systolic is not None and 70 <= systolic <= 240 else None
        valid_diastolic = diastolic if diastolic is not None and 40 <= diastolic <= 140 else None
        valid_pulse = pulse if pulse is not None and 30 <= pulse <= 220 else None
        valid_temperature = (
            temperature if temperature is not None and 30 <= temperature <= 43 else None
        )
        complaint_parts = [
            item.strip()
            for item in re.split(r"[,\n]", f"{chief}\n{symptoms}")
            if item.strip()
        ]
        triage_symptoms = []
        for item in complaint_parts:
            extracted_symptoms = extract_patient_info(item)["symptoms"]
            triage_symptoms.extend(extracted_symptoms or [item.lower()])
        data = {
            "name": name, "age": age,
            "blood_pressure": {
                "systolic": systolic, "diastolic": diastolic,
            },
            "pulse": pulse, "temperature": temperature,
            "symptoms": triage_symptoms,
        }
        result = assess_patient(data)
        if result["triage_status"] != "EMERGENCY":
            if valid_age is None: errors.append("Age must be between 1 and 120.")
            if systolic is None: errors.append("Systolic BP is required before triage.")
            elif valid_systolic is None: errors.append("Systolic BP is outside plausible range.")
            if diastolic is None: errors.append("Diastolic BP is required before triage.")
            elif valid_diastolic is None: errors.append("Diastolic BP is outside plausible range.")
            if valid_systolic is not None and valid_diastolic is not None and valid_systolic <= valid_diastolic:
                errors.append("Systolic BP should be greater than diastolic BP.")
            if pulse is None: errors.append("Pulse is required before triage.")
            elif valid_pulse is None: errors.append("Pulse is outside plausible range.")
            if temperature is None: errors.append("Temperature is required before triage.")
            elif valid_temperature is None: errors.append("Temperature is outside plausible range.")
        if result["triage_status"] == "EMERGENCY":
            st.error("EMERGENCY RED FLAG: alert qualified clinical staff immediately. Do not wait for an OPD token.")
            if any(value is None for value in (
                valid_age, valid_systolic, valid_diastolic, valid_pulse, valid_temperature,
            )):
                st.warning("Missing or implausible demographics/vitals are stored as blank; escalation takes priority.")
        if errors:
            for error in errors: st.error(error)
        else:
            record = {
                "patient_id": pid, "name": name, "age": valid_age, "gender": gender,
                "phone": phone, "preferred_language": language,
                "chief_complaint": chief, "reported_symptoms": symptoms,
                "systolic": valid_systolic, "diastolic": valid_diastolic,
                "pulse": valid_pulse, "temperature": valid_temperature,
                "additional_notes": notes, "triage_status": result["triage_status"],
                "recommended_department": result["recommended_department"],
                "requires_human_review": result["requires_human_review"],
                "emergency_alert": result["emergency_alert"],
                "registered_at": datetime.now().isoformat(timespec="seconds"),
            }
            register_patient(record)
            st.session_state["last_patient"] = record
            st.success(f"Patient {name} registered successfully with ID {pid}.")
            if result["triage_status"] == "EMERGENCY":
                st.error("Emergency cases are never eligible for ordinary OPD tokens. Escalate immediately.")
            elif result["triage_status"] == "ROUTINE":
                st.info("Routine case recorded. Confirm a doctor and allocate a token from Token Management.")
            else:
                st.warning("This case requires staff review and cannot receive an ordinary OPD token.")


elif page == "AI Triage Agent":
    page_header("AI Triage Agent", "Extract, review, route, and protect")
    text = st.text_area("Paste free-text patient description", height=150,
                        placeholder="Patient name is Ravi, age 55. He is experiencing chest pain...")
    if st.button("Extract & Assess", type="primary"):
        if not text.strip():
            st.warning("Please enter a patient description.")
        else:
            extracted = extract_patient_info(text)
            triage = assess_patient(extracted)
            if triage["token_eligible"]:
                triage["recommended_department"] = recommend_department(extracted["symptoms"], extracted["age"])
            st.session_state["extracted"] = extracted
            st.session_state["triage"] = triage
            log_action("Extracted information confirmation", None, "free-text extraction completed")
            log_action("Triage result", None, triage["triage_status"])

    if "extracted" in st.session_state:
        extracted = st.session_state["extracted"]
        triage = st.session_state["triage"]
        left, right = st.columns(2)
        with left:
            st.subheader("Extracted Information")
            st.json(extracted)
        with right:
            st.subheader("Triage Assessment")
            status = triage["triage_status"]
            if status == "EMERGENCY":
                st.markdown('<div class="emergency-box"><b>EMERGENCY</b><br>Alert qualified clinical staff immediately. Do not wait for ordinary OPD allocation.</div>', unsafe_allow_html=True)
            elif status == "MANUAL REVIEW":
                st.markdown('<div class="emergency-box"><b>MANUAL REVIEW</b><br>Correct or clarify missing and implausible information before routing.</div>', unsafe_allow_html=True)
            else:
                st.markdown(f'<div class="info-box"><b>{status}</b><br>{triage["reason"]}</div>', unsafe_allow_html=True)
            st.write("**Reason:**", triage["reason"])
            st.write("**Recommended department:**", triage["recommended_department"])
            st.write("**Human review:**", "Required" if triage["requires_human_review"] else "Not required")
            st.write("**Token eligible:**", "Yes" if triage["token_eligible"] else "No")

        if triage["token_eligible"]:
            st.divider()
            st.subheader("Confirm Doctor & Allocate Token")
            available = get_available_doctors(triage["recommended_department"])
            if not available:
                st.warning("No available doctor for this department. Choose another displayed department or review manually.")
            else:
                labels = [f"{d['name']} | {d['consultation_room']} | {d['allocated_tokens']}/{d['max_daily_tokens']}" for d in available]
                selected = st.selectbox("Available Doctor", range(len(labels)), format_func=lambda i: labels[i])
                doctor = available[selected]
                if st.button("Confirm and Allocate Token", type="primary"):
                    pid = generate_patient_id()
                    record = {
                        "patient_id": pid, "name": extracted["name"] or "Name not extracted",
                        "age": extracted["age"], "gender": "Not provided",
                        "phone": "", "preferred_language": "English",
                        "chief_complaint": " | ".join(extracted["symptoms"]),
                        "reported_symptoms": " | ".join(extracted["symptoms"]),
                        "systolic": extracted["blood_pressure"]["systolic"],
                        "diastolic": extracted["blood_pressure"]["diastolic"],
                        "pulse": extracted["pulse"], "temperature": extracted["temperature"],
                        "additional_notes": "Created through AI Triage Agent",
                        "triage_status": triage["triage_status"],
                        "recommended_department": triage["recommended_department"],
                        "requires_human_review": triage["requires_human_review"],
                        "emergency_alert": triage["emergency_alert"],
                        "registered_at": datetime.now().isoformat(timespec="seconds"),
                    }
                    try:
                        register_patient(record)
                        allocation = allocate_token(pid, doctor["doctor_id"], triage["recommended_department"], triage["triage_status"])
                        st.session_state["last_token"] = allocation
                        st.session_state["last_patient"] = record
                        st.success(f"Token allocated: {allocation['token_number']} | {allocation['doctor_name']} | Room {allocation['consultation_room']}")
                    except Exception as exc:
                        st.error(str(exc))


elif page == "Doctor Availability":
    page_header("Doctor Availability", "Live fictional roster and daily capacity")
    departments = ["All"] + sorted({d["department"] for d in get_doctors()})
    dept = st.selectbox("Filter by department", departments)
    doctors = get_doctors() if dept == "All" else get_doctors(dept)
    for d in doctors:
        c1,c2,c3,c4,c5 = st.columns([2,2,2,2,2])
        with c1: st.markdown(f"**{d['name']}**")
        with c2: st.write(d["department"])
        with c3: st.write(d["consultation_room"])
        with c4: st.write(f"{d['allocated_tokens']} / {d['max_daily_tokens']} tokens")
        with c5:
            if d["availability_status"] == "Available":
                if st.button("Mark Unavailable", key=f"u_{d['doctor_id']}"):
                    set_availability(d["doctor_id"], "Unavailable")
                    st.rerun()
            else:
                if st.button("Mark Available", key=f"a_{d['doctor_id']}"):
                    set_availability(d["doctor_id"], "Available")
                    st.rerun()
    st.caption("All roster names are fictional demonstration data.")


elif page == "Token Management":
    page_header("Token Management", "Monitor and update the consultation queue")
    latest_allocation = st.session_state.get("latest_token_allocation")
    if latest_allocation:
        st.success(
            f"Most recently generated: {latest_allocation['token_number']} · "
            f"{latest_allocation['doctor_name']} · Room {latest_allocation['consultation_room']}."
        )
    eligible_patients = fetch_all("""
        SELECT p.patient_id, p.name, p.recommended_department, p.triage_status
        FROM patients p
        WHERE p.triage_status='ROUTINE'
          AND NOT EXISTS (
              SELECT 1 FROM tokens t
              WHERE t.patient_id=p.patient_id AND t.allocation_date=?
                AND t.status!='Cancelled'
          )
        ORDER BY p.registered_at DESC
    """, (date.today().isoformat(),))
    if eligible_patients:
        st.subheader("Allocate an OPD token")
        st.caption("Routine cases without an active token are listed here. Emergency and manual-review cases are excluded.")
        patient_ids = [p["patient_id"] for p in eligible_patients]
        selected_patient_id = st.selectbox(
            "Patient ready for token",
            patient_ids,
            format_func=lambda patient_id: next(
                f"{p['name']} · {p['patient_id']} · {p['recommended_department'] or 'General Medicine'}"
                for p in eligible_patients if p["patient_id"] == patient_id
            ),
        )
        selected_patient = next(p for p in eligible_patients if p["patient_id"] == selected_patient_id)
        department = selected_patient["recommended_department"] or "General Medicine"
        available_doctors = get_available_doctors(department)
        if available_doctors:
            doctor_options = {
                d["doctor_id"]: d for d in available_doctors
            }
            doctor_id = st.selectbox(
                "Available doctor and consultation room",
                list(doctor_options),
                format_func=lambda value: (
                    f"{doctor_options[value]['name']} · Room "
                    f"{doctor_options[value]['consultation_room']} · "
                    f"{doctor_options[value]['max_daily_tokens'] - doctor_options[value]['allocated_tokens']} slots left"
                ),
            )
            if st.button("Generate Token", type="primary", key="generate_opd_token"):
                try:
                    allocation = allocate_token(
                        selected_patient_id,
                        doctor_id,
                        department,
                        selected_patient["triage_status"],
                    )
                    st.session_state["latest_token_allocation"] = allocation
                    st.success(
                        f"Token {allocation['token_number']} generated for "
                        f"{allocation['doctor_name']} · Room {allocation['consultation_room']}."
                    )
                    st.rerun()
                except (ValueError, RuntimeError) as exc:
                    st.error(str(exc))
        else:
            st.warning(
                f"No available doctor or remaining capacity in {department}. "
                "Review availability or ask clinical staff to confirm an alternative department."
            )
    else:
        st.info("No routine patients are waiting for token allocation.")

    rows = fetch_all("""
        SELECT t.token_number,p.name,t.department,d.name AS doctor_name,
               t.consultation_room,t.allocation_date,t.allocation_time,t.status
        FROM tokens t LEFT JOIN patients p ON p.patient_id=t.patient_id
        LEFT JOIN doctors d ON d.doctor_id=t.doctor_id
        WHERE t.allocation_date=?
        ORDER BY t.token_number DESC
    """, (date.today().isoformat(),))
    if rows:
        token_frame = pd.DataFrame(rows)
        token_frame.columns = [
            "Token", "Patient", "Department", "Doctor", "Consultation Room",
            "Date", "Time", "Status",
        ]
        st.subheader("Token queue")
        st.dataframe(token_frame, width="stretch", hide_index=True)
        token_numbers = [r["token_number"] for r in rows]
        selected = st.selectbox(
            "Select token",
            token_numbers,
            format_func=lambda value: next(
                f"{value} · {row['name']} · {row['consultation_room']} · {row['status']}"
                for row in rows if row["token_number"] == value
            ),
        )
        selected_status = next(r["status"] for r in rows if r["token_number"] == selected)
        if selected_status in {"Waiting", "In Consultation"}:
            c1,c2,c3 = st.columns(3)
            with c1:
                if selected_status == "Waiting" and st.button("Mark In Consultation"):
                    try:
                        update_token_status(selected, "In Consultation")
                        st.success("Status updated.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
            with c2:
                if st.button("Mark Completed"):
                    try:
                        update_token_status(selected, "Completed")
                        st.success("Consultation completed.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
            with c3:
                if st.button("Cancel Token"):
                    try:
                        update_token_status(selected, "Cancelled")
                        st.warning("Token cancelled.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        else:
            st.caption(f"This token is {selected_status.lower()} and has no further available actions.")
    else:
        st.info("No tokens have been allocated.")


elif page == "Patient Records":
    page_header("Patient Records", "Search, filter, and review patient history")
    search = st.text_input("Search by name or patient ID")
    col1,col2,col3 = st.columns(3)
    with col1: status_filter = st.selectbox("Triage status", ["All","EMERGENCY","URGENT","ROUTINE","MANUAL REVIEW"])
    with col2: date_filter = st.date_input("Registration date", value=None)
    with col3:
        departments = ["All"] + sorted({
            d["recommended_department"]
            for d in fetch_all("SELECT recommended_department FROM patients")
            if d["recommended_department"]
        })
        dept_filter = st.selectbox("Department", departments)
    rows = fetch_all("SELECT * FROM patients ORDER BY registered_at DESC")
    if search:
        q = search.lower()
        rows = [r for r in rows if q in r["name"].lower() or q in r["patient_id"].lower()]
    if status_filter != "All": rows = [r for r in rows if r["triage_status"] == status_filter]
    if date_filter: rows = [r for r in rows if str(r["registered_at"]).startswith(date_filter.isoformat())]
    if dept_filter != "All": rows = [r for r in rows if r["recommended_department"] == dept_filter]
    if rows:
        df = pd.DataFrame(rows)[["patient_id","name","age","gender","phone","triage_status","recommended_department","registered_at"]]
        df.columns = ["Patient ID","Name","Age","Gender","Phone","Triage","Department","Registered"]
        st.dataframe(df, width="stretch", hide_index=True)
        selected_id = st.selectbox("View patient", [r["patient_id"] for r in rows])
        selected = next(r for r in rows if r["patient_id"] == selected_id)
        st.subheader("Patient Overview")
        with st.container(border=True):
            st.markdown(f"### {selected['name']}  ·  `{selected['patient_id']}`")
            st.caption(
                f"{selected.get('triage_status') or 'Not assessed'}"
                f"  ·  {selected.get('recommended_department') or 'Department not assigned'}"
                f"  ·  Registered {selected.get('registered_at') or 'time unavailable'}"
            )
            st.divider()
            detail_a, detail_b, detail_c = st.columns(3)
            with detail_a:
                st.markdown("**Patient**")
                st.write(f"Age: {selected.get('age') or 'Not recorded'}")
                st.write(f"Gender: {selected.get('gender') or 'Not recorded'}")
                st.write(f"Phone: {selected.get('phone') or 'Not recorded'}")
                st.write(f"Language: {selected.get('preferred_language') or 'Not recorded'}")
            with detail_b:
                st.markdown("**Reported concerns**")
                st.write(selected.get("chief_complaint") or "Chief complaint not recorded")
                st.caption(selected.get("reported_symptoms") or "Symptoms not recorded")
            with detail_c:
                st.markdown("**Recorded vitals**")
                systolic = selected.get("systolic")
                diastolic = selected.get("diastolic")
                bp = f"{systolic}/{diastolic} mmHg" if systolic is not None and diastolic is not None else "Not recorded"
                pulse = f"{selected['pulse']} BPM" if selected.get("pulse") is not None else "Not recorded"
                temperature = f"{selected['temperature']} °C" if selected.get("temperature") is not None else "Not recorded"
                st.write(f"Blood pressure: {bp}")
                st.write(f"Pulse: {pulse}")
                st.write(f"Temperature: {temperature}")
            if selected.get("additional_notes"):
                st.divider()
                st.markdown("**Additional notes**")
                st.write(selected["additional_notes"])
        patient_tokens = fetch_all("""
            SELECT t.token_number, t.department, d.name AS doctor,
                   t.consultation_room, t.allocation_time, t.status
            FROM tokens t
            LEFT JOIN doctors d ON d.doctor_id=t.doctor_id
            WHERE t.patient_id=?
            ORDER BY t.token_id DESC
        """, (selected_id,))
        st.subheader("Allocated Tokens")
        if patient_tokens:
            token_df = pd.DataFrame(patient_tokens)
            token_df.columns = ["Token", "Department", "Doctor", "Room", "Time", "Status"]
            st.dataframe(token_df, width="stretch", hide_index=True)
        else:
            st.info("No token allocated.")
    else:
        st.info("No matching patient records.")


elif page == "Consultation Slips":
    page_header("Consultation Slips", "Generate, preview, download, and print")
    patients = fetch_all("SELECT * FROM patients ORDER BY registered_at DESC")
    if not patients:
        st.info("Register a patient to generate a consultation slip.")
    else:
        ids = [p["patient_id"] for p in patients]
        selected_id = st.selectbox("Patient", ids)
        patient = next(p for p in patients if p["patient_id"] == selected_id)
        language = st.radio("Slip Language", ["English","Hindi"], horizontal=True)
        token_row = fetch_all(
            """
            SELECT * FROM tokens
            WHERE patient_id=? AND allocation_date=? AND status!='Cancelled'
            ORDER BY token_id DESC LIMIT 1
            """,
            (selected_id, date.today().isoformat()),
        )
        token = None
        if token_row:
            tr = token_row[0]
            doctor = fetch_all("SELECT name,consultation_room FROM doctors WHERE doctor_id=?", (tr["doctor_id"],))
            token = {
                "token_number": tr["token_number"],
                "doctor_name": doctor[0]["name"] if doctor else "Unassigned",
                "consultation_room": tr["consultation_room"],
            }
        slip_signature = f"{selected_id}:{language}:{token['token_number'] if token else ''}"
        if st.button("Generate PDF", type="primary"):
            try:
                path = generate_slip_pdf(patient, token, language)
                st.session_state["slip_path"] = str(path)
                st.session_state["slip_signature"] = slip_signature
                st.success("Consultation slip generated.")
            except RuntimeError as exc:
                st.error(str(exc))
        if (
            st.session_state.get("slip_path")
            and st.session_state.get("slip_signature") == slip_signature
        ):
            path = st.session_state["slip_path"]
            try:
                with open(path, "rb") as f:
                    pdf_bytes = f.read()
            except OSError as exc:
                st.error(f"Could not read the generated PDF: {exc}")
                pdf_bytes = None
            if pdf_bytes is None:
                st.stop()
            st.download_button(
                    "Download PDF",
                    pdf_bytes,
                    file_name=Path(path).name,
                    mime="application/pdf",
                )
            pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii")
            st.html(
                f"""
                <button onclick="openAndPrint()" style="
                    background:#2563EB;color:white;border:0;border-radius:8px;
                    padding:10px 16px;font-weight:700;cursor:pointer;">
                    Open / Print PDF
                </button>
                <script>
                function openAndPrint(){{
                    const bytes = atob("{pdf_b64}");
                    const arr = new Uint8Array(bytes.length);
                    for (let i=0;i<bytes.length;i++) arr[i]=bytes.charCodeAt(i);
                    const blob = new Blob([arr], {{type:"application/pdf"}});
                    window.open(URL.createObjectURL(blob), "_blank");
                }}
                </script>
                """,
                unsafe_allow_javascript=True,
            )


elif page == "Guided Demo":
    render_guided_demo(register_patient, valid_phone, page_header)


elif page == "About the Agent":
    page_header("About the Agent", "Workflow, safety model, and limitations", live=False)
    st.markdown("""
    ### Smart OPD
    This application provides administrative patient triage and OPD token support.

    **Safety model**
    - Uses transparent regex and rule-based extraction.
    - Emergency red flags trigger immediate escalation.
    - Ambiguous or incomplete records require manual review.
    - Routine classification does not rule out medical emergencies.
    - Department recommendations are administrative suggestions, not diagnoses.

    **Limitations**
    This prototype is not a validated clinical decision support system and must not replace
    examination by qualified healthcare professionals. All doctor roster entries are
    fictional demonstration data.

    **Audit trail**
    Registrations, extraction confirmations, triage outcomes, allocations, cancellations,
    and completions are recorded in SQLite.
    """)
