from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
ASSETS_DIR = BASE_DIR / "assets"
FONT_DIR = ASSETS_DIR / "fonts"
DB_PATH = DATA_DIR / "smart_opd.db"
HOSPITAL_NAME = "Demo Hospital"

EMERGENCY_SYMPTOMS = (
    "chest pain", "severe chest pain", "difficulty breathing",
    "severe breathing", "shortness of breath", "cannot breathe",
    "unconscious",
    "fainted", "stroke", "facial droop", "slurred speech",
    "severe bleeding", "uncontrolled bleeding", "seizure",
    "convulsion", "severe allergic", "severe allergic reaction", "anaphylaxis",
)

URGENT_SYMPTOMS = (
    "high fever", "persistent vomiting", "severe headache",
    "severe abdominal pain", "dehydration", "confusion",
    "dizziness", "fainting", "blood in stool", "severe injury",
)
