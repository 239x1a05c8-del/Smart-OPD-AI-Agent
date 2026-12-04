# SMART OPD

**AI-Powered Patient Triage & Smart Token Management**

Smart OPD is a working Windows-friendly Streamlit application that supports walk-in patient registration, transparent rule-based triage, administrative department routing, SQLite-backed doctor availability, daily token allocation, and bilingual consultation slips.

> **Safety disclaimer:** This project is an administrative demonstration and is **not** a validated clinical decision support tool. It must not replace examination or decisions by qualified clinical staff. Doctor names and roster data are fictional.

## Problem Statement

OPD reception desks need a reliable, fast workflow for collecting patient information, identifying possible emergencies, routing non-emergency cases, and preventing over-allocation of doctor capacity.

## Proposed Solution

The application combines regular-expression extraction, configurable transparent rules, SQLite persistence, doctor capacity checks, and bilingual PDF generation. Emergency and manual-review cases are deliberately prevented from receiving ordinary OPD tokens.

## Key Features

- Real-time SQLite dashboard
- Validated patient registration
- Free-text patient information extraction
- Emergency, urgent, routine, and manual-review triage
- Symptom-to-department recommendations
- Fictional doctor roster and availability management
- Race-safe daily token allocation
- Token queue status actions
- English and Hindi PDF consultation slips
- Patient search and filtering
- Audit logging
- A 12-module Guided Demo with timed and manual presentation modes

## Technology Stack

- Python 3.11+
- Streamlit
- SQLite
- Pandas
- ReportLab
- HarfBuzz shaping via uharfbuzz for Devanagari PDF text
- pytest

## Architecture

- `app.py`: Streamlit dashboard and workflows
- `database.py`: schema initialization and SQLite access
- `symptom_extractor.py`: local regex and keyword extraction
- `triage_agent.py`: safety-first triage rules
- `department_router.py`: administrative department recommendations
- `doctor_database.py`: roster and availability queries
- `token_manager.py`: transactional token allocation
- `consultation_slip.py`: PDF generation
- `audit_logger.py`: audit trail
- `guided_demo.py`: timed workflow, demo-only SQLite scope, and downloadable demo slips
- `config.py`: thresholds and application paths

## Agent Workflow

1. Receptionist registers a patient or pastes free text.
2. The extractor identifies name, age, symptoms, BP, pulse, and temperature.
3. Staff confirms the extracted information.
4. The triage engine checks red flags, completeness, plausibility, and urgency.
5. Emergency cases escalate immediately.
6. Manual-review cases stop for correction or clinical assessment.
7. Eligible cases are assigned an administrative department.
8. The staff selects an available doctor.
9. From **Token Management**, select an eligible routine patient and an available doctor/consultation room, then choose **Generate Token**.
10. The system allocates a unique daily token.
11. A bilingual PDF slip is generated and saved.

Patients registered directly on the **Register Patient** page are saved for staff review.
They do not receive a token automatically: staff must open **Token Management**, confirm
the doctor and room, and generate the token. Only routine cases can receive ordinary OPD
tokens; urgent, emergency, and manual-review cases are excluded. Emergency red flags are
checked before demographic or vital-sign completeness so invalid age or missing vitals
cannot suppress escalation.

## Database Structure

- `patients`: demographic, symptoms, vitals, triage, and registration data
- `doctors`: fictional roster, availability, capacity, and room
- `tokens`: daily token and consultation status
- `audit_logs`: important workflow actions and timestamps

## Windows Installation

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

The database and fictional doctors are initialized automatically on first launch. No paid
API or external service is required.

For a clean setup:

```powershell
cd "C:\path\to\smart-opd-agent"
python --version
python -m venv venv
venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
streamlit run app.py
```

Open the local URL printed by Streamlit, usually `http://localhost:8501`.

## Guided Demo

Open **Guided Demo** in the sidebar and choose **Start Demo** for the approximately
two-minute, 12-stage walkthrough, or **Explore Individual Modules** to advance at your
own pace. The workflow runs the existing extraction, triage, routing, doctor, token,
PDF, patient-search, and audit services against a separate SQLite database at
`data/guided_demo/smart_opd_demo.db`. Its fictional patient records, token capacity,
audit trail, and generated English/Hindi slips are never written to the live OPD
database. The **Reset DEMO Data** control clears only this isolated demo storage.

The timer supports pause/resume and manual previous/next navigation. Each stage reports
its actual execution result; a missing Hindi font, unavailable doctor, failed database
operation, or other runtime error is shown as a warning or failure rather than a
success-shaped placeholder. The emergency stage verifies the token service rejects an
ordinary OPD token, and the incomplete-vitals stage verifies manual review likewise
blocks automatic allocation. Demo doctors are fictional.

## Testing

```powershell
pytest -q
```

To rerun only PDF tests:

```powershell
pytest -q tests/test_pdf.py tests/test_tokens.py
```

## Example Patient Inputs

Routine:

```text
Patient name is Meera, age 30. She has a mild cough and temperature 37 degrees Celsius. BP is 118/76 and pulse is 72.
```

Emergency:

```text
Patient name is Ravi, age 55. He has chest pain, sweating and severe difficulty breathing. BP is 160/100, pulse is 115.
```

## Safe Failure Scenario

When symptoms or vitals are missing or implausible, the application returns `MANUAL REVIEW`. It does not estimate a diagnosis or allocate a routine token. Emergency symptoms always return `EMERGENCY` and require immediate escalation.

## Hindi PDF Setup

Hindi slips require a Devanagari font with the characters used by the app and HarfBuzz
shaping support. On Windows, the app checks `C:\Windows\Fonts\Nirmala.ttc` (Nirmala UI).
On Linux, it checks the system Noto Sans Devanagari location. You can point to another
compatible TrueType font with `SMART_OPD_DEVANAGARI_FONT`. The app fails explicitly if
it cannot find a font that supports the required glyphs and shaping; it does not silently
substitute Helvetica or a font for another script. Install dependencies with
`pip install -r requirements.txt` to include `uharfbuzz`.

## Limitations

- Regex extraction cannot replace confirmed receptionist review.
- Rule thresholds are conservative examples and are not clinical standards.
- A normal vital sign does not rule out an emergency.
- Hindi PDF rendering depends on a Devanagari-compatible font being installed.
- Internet and paid AI services are not required.

## Future Enhancements

- Optional multilingual NLP models
- Clinician-configurable triage policies
- Role-based authentication
- Printer integration
- SMS/WhatsApp notification providers
- External EHR integration
- Docker deployment

## Streamlit Community Cloud Deployment

1. Create a public GitHub repository.
2. Commit the project without `data/smart_opd.db` or generated PDFs.
3. In Streamlit Community Cloud, create a new app.
4. Select `app.py` as the entry point.
5. Set Python requirements from `requirements.txt`.
6. The app initializes its demo SQLite database in ephemeral storage on first launch.

For persistent production data, replace SQLite initialization with a managed database
before deployment. Community Cloud storage may reset or become unavailable across
restarts, so do not use the demo database for real patient records.
