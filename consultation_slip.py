from pathlib import Path
from datetime import datetime
import os
import re
import textwrap

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.lib.colors import HexColor

from config import ASSETS_DIR, FONT_DIR, HOSPITAL_NAME


FONT_NAME = "SmartOPDDevanagari"


def generate_hindi_instructions(status):
    if status == "EMERGENCY":
        return "तुरंत आपातकालीन टीम को सूचित करें। प्रतीक्षा न करें और योग्य क्लिनिकल कर्मचारियों से तत्काल सहायता लें।"
    return "कृपया निर्धारित ओपीडी प्रतीक्षा क्षेत्र में प्रतीक्षा करें। अपना टोकन नंबर अपने पास रखें। यदि आपके लक्षण बिगड़ते हैं, तो तुरंत फ्रंट डेस्क को सूचित करें।"


def _font_candidates():
    candidates = [
        os.environ.get("SMART_OPD_DEVANAGARI_FONT"),
        str(FONT_DIR / "Nirmala.ttc"),
        str(FONT_DIR / "Nirmala.ttf"),
        str(FONT_DIR / "NotoSansDevanagari-Regular.ttf"),
        r"C:\Windows\Fonts\Nirmala.ttc",
        r"C:\Windows\Fonts\Nirmala.ttf",
        r"C:\Windows\Fonts\Mangal.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    ]
    return [Path(path) for path in candidates if path]


def _hindi_text():
    return "निर्देश " + generate_hindi_instructions("EMERGENCY") + generate_hindi_instructions("ROUTINE")


def _missing_devanagari_glyphs(font, texts):
    codepoints = {
        ord(char)
        for text in texts
        for char in text
        if 0x0900 <= ord(char) <= 0x097F
    }
    return {
        codepoint
        for codepoint in codepoints
        if font.face.charToGlyph.get(codepoint, 0) == 0
    }


def find_unicode_font():
    required_text = _hindi_text()
    for path in _font_candidates():
        if not path.is_file():
            continue
        try:
            font = TTFont(FONT_NAME, str(path), subfontIndex=0, shapable=True)
        except (OSError, ValueError, TTFError):
            continue
        if not font.shapable or _missing_devanagari_glyphs(font, [required_text]):
            continue
        if FONT_NAME not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(font)
        return str(path)
    return None


def _wrap_value(value, width=68):
    rendered = str(value)
    return textwrap.wrap(
        rendered,
        width=width,
        break_long_words=True,
        break_on_hyphens=False,
    ) or [""]


def generate_slip_pdf(patient, token=None, language="English", output_dir=None):
    is_hindi = language == "Hindi"
    font_name = "Helvetica"
    if is_hindi:
        font_path = find_unicode_font()
        if font_path is None:
            raise RuntimeError(
                "Hindi PDF needs a Devanagari font with shaping support. Install "
                "Nirmala UI or Noto Sans Devanagari and the project requirements."
            )
        font_name = FONT_NAME

    output_dir = Path(output_dir or (ASSETS_DIR / "generated"))
    output_dir.mkdir(parents=True, exist_ok=True)
    pid = str(patient["patient_id"])
    safe_pid = re.sub(r"[^A-Za-z0-9._-]", "_", pid)
    suffix = "hi" if is_hindi else "en"
    output_path = output_dir / f"{safe_pid}_{suffix}_consultation_slip.pdf"

    c = canvas.Canvas(str(output_path), pagesize=A4)
    width, height = A4
    c.setFillColor(HexColor("#0B6FA4"))
    c.rect(0, height - 90, width, 90, fill=1, stroke=0)
    c.setFillColor(HexColor("#FFFFFF"))
    c.setFont(font_name, 20)
    c.drawString(50, height - 45, HOSPITAL_NAME, shaping=is_hindi)
    c.setFont(font_name, 11)
    c.drawString(50, height - 68, "SMART OPD - Consultation Slip")

    missing = "उपलब्ध नहीं" if is_hindi else "Not available"
    systolic = patient.get("systolic")
    diastolic = patient.get("diastolic")
    pulse = patient.get("pulse")
    temperature = patient.get("temperature")
    labels = (
        [
            "रोगी ID", "रोगी का नाम", "आयु", "लिंग", "लक्षण", "रक्तचाप",
            "नाड़ी", "तापमान", "ट्रायेज स्थिति", "विभाग", "डॉक्टर", "कमरा",
            "टोकन संख्या", "पंजीकरण तिथि",
        ]
        if is_hindi
        else [
            "Patient ID", "Patient Name", "Age", "Gender", "Symptoms",
            "Blood Pressure", "Pulse", "Temperature", "Triage Status",
            "Assigned Department", "Doctor", "Consultation Room", "Token Number",
            "Registration Date",
        ]
    )
    doctor_value = (
        token["doctor_name"]
        if token
        else ("टोकन आवंटित नहीं" if is_hindi else "No token allocated")
    )
    fields = [
        (pid, patient.get("name") or missing),
        (patient.get("age") if patient.get("age") is not None else missing,
         patient.get("gender") or missing),
        (patient.get("reported_symptoms") or missing,
         f"{systolic if systolic is not None else '-'}/{diastolic if diastolic is not None else '-'}"),
        (f"{pulse if pulse is not None else '-'} BPM",
         f"{temperature if temperature is not None else '-'} °C"),
        (patient.get("triage_status") or "Not assessed",
         patient.get("recommended_department") or "Not assigned"),
        (doctor_value, token["consultation_room"] if token else "-"),
        (token["token_number"] if token else "-",
         str(patient.get("registered_at") or datetime.now().isoformat())),
    ]
    if is_hindi and _missing_devanagari_glyphs(
        pdfmetrics.getFont(font_name),
        labels
        + [str(value) for pair in fields for value in pair]
        + ["निर्देश", generate_hindi_instructions(patient.get("triage_status"))],
    ):
        raise RuntimeError(
            "The installed Devanagari font does not support all Hindi characters in this patient's details."
        )
    flattened_fields = [
        (labels[index], value)
        for index, pair in enumerate(fields)
        for value in pair
    ]
    label_x, value_x = 50, 180
    y = height - 130
    for label, value in flattened_fields:
        lines = _wrap_value(value)
        if y - 14 * len(lines) < 205:
            c.showPage()
            y = height - 55
            c.setFillColor(HexColor("#1F2937"))
        c.setFont(font_name, 10)
        c.setFillColor(HexColor("#64748B"))
        c.drawString(label_x, y, label, shaping=is_hindi)
        c.setFillColor(HexColor("#111827"))
        for line in lines:
            c.drawString(value_x, y, line, shaping=is_hindi and any(ord(ch) > 127 for ch in line))
            y -= 14
        y -= 8

    c.setFillColor(HexColor("#EFF6FF"))
    c.roundRect(45, 85, width - 90, 95, 8, fill=1, stroke=0)
    c.setFillColor(HexColor("#1E3A5F"))
    c.setFont(font_name, 10)
    if is_hindi:
        text = generate_hindi_instructions(patient.get("triage_status"))
        heading = "निर्देश"
    elif patient.get("triage_status") == "EMERGENCY":
        text = "Escalate immediately to qualified clinical staff. Do not wait for an ordinary OPD token."
        heading = "Instructions"
    else:
        text = "Please wait in the assigned OPD waiting area. Keep your token number available. Inform the front desk immediately if your symptoms worsen."
        heading = "Instructions"
    c.drawString(55, 145, heading, shaping=is_hindi)
    c.setFont(font_name, 9)
    lines = textwrap.wrap(text, width=100, break_long_words=True, break_on_hyphens=False)
    for index, line in enumerate(lines):
        c.drawString(55, 125 - 14 * index, line, shaping=is_hindi)

    c.setFillColor(HexColor("#94A3B8"))
    c.setFont(font_name, 8)
    c.drawString(50, 45, "Demonstration only - not a validated clinical decision support tool.")
    c.save()
    return output_path
