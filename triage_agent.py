import re

from config import EMERGENCY_SYMPTOMS, URGENT_SYMPTOMS


RECOGNIZED_SYMPTOMS = {
    "chest pain", "severe chest pain", "sweating", "difficulty breathing",
    "severe breathing difficulty", "breathing difficulty", "shortness of breath",
    "cough", "fever", "headache", "dizziness", "unconscious", "fainted",
    "stroke", "facial droop", "slurred speech", "severe bleeding",
    "seizure", "convulsion", "nausea", "vomiting", "abdominal pain",
    "bone injury", "skin rash", "joint pain", "ear pain", "sore throat",
    "body ache", "palpitations", "weakness", "cannot breathe",
    "severe allergic reaction", "anaphylaxis", "uncontrolled bleeding",
    "high fever", "persistent vomiting", "severe headache",
    "severe abdominal pain", "dehydration", "confusion", "fainting",
    "blood in stool", "severe injury",
}


def _number(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _has_unnegated_term(text, term):
    for match in re.finditer(re.escape(term), text):
        clause_start = max(
            text.rfind(mark, 0, match.start())
            for mark in (".", ";", ",", "\n")
        ) + 1
        preceding = text[clause_start:match.start()].strip()
        if not re.search(
            r"\b(?:no|not|denies?|denied|without|negative for|does not have|doesn't have)"
            r"\b(?:[\w'-]+\s+){0,2}$",
            preceding,
        ):
            return True
    return False


def assess_patient(data):
    raw_symptoms = data.get("symptoms") or []
    if isinstance(raw_symptoms, str):
        raw_symptoms = [raw_symptoms]
    symptoms = [str(s).lower().strip() for s in raw_symptoms if str(s).strip()]
    symptoms = [
        symptom for symptom in symptoms
        if any(_has_unnegated_term(symptom, term) for term in RECOGNIZED_SYMPTOMS)
        or not any(term in symptom for term in RECOGNIZED_SYMPTOMS)
    ]
    age = _number(data.get("age"))
    bp = data.get("blood_pressure")
    if not isinstance(bp, dict):
        bp = {}
    systolic = _number(bp.get("systolic"))
    diastolic = _number(bp.get("diastolic"))
    pulse = _number(data.get("pulse"))
    temperature = _number(data.get("temperature"))
    name = data.get("name")

    unknown_symptom = bool(symptoms) and any(
        not any(
            _has_unnegated_term(symptom, recognized)
            for recognized in RECOGNIZED_SYMPTOMS
        )
        for symptom in symptoms
    )

    combined_symptoms = " ".join(symptoms)
    emergency = any(
        _has_unnegated_term(symptom, flag)
        for symptom in symptoms
        for flag in EMERGENCY_SYMPTOMS
    )

    emergency = emergency or (
        systolic is not None and systolic >= 220
    ) or (
        diastolic is not None and diastolic >= 130
    )

    if emergency:
        return {
            "triage_status": "EMERGENCY",
            "reason": "One or more major red flags require immediate qualified clinical assessment.",
            "recommended_department": "Emergency Department",
            "requires_human_review": True,
            "emergency_alert": True,
            "token_eligible": False,
        }

    missing_name = "name" in data and (name is None or not str(name).strip())
    invalid_numeric = any(
        value is not None and parsed is None
        for value, parsed in (
            (data.get("age"), age),
            (bp.get("systolic"), systolic),
            (bp.get("diastolic"), diastolic),
            (data.get("pulse"), pulse),
            (data.get("temperature"), temperature),
        )
    )
    missing = missing_name or invalid_numeric or (
        age is None or
        not symptoms or
        systolic is None or diastolic is None or
        pulse is None or temperature is None or
        unknown_symptom
    )
    implausible = (
        (age is not None and (age < 0 or age > 120 or not age.is_integer())) or
        (systolic is not None and not 70 <= systolic <= 240) or
        (diastolic is not None and not 40 <= diastolic <= 140) or
        (systolic is not None and diastolic is not None and systolic <= diastolic) or
        (pulse is not None and not 30 <= pulse <= 220) or
        (temperature is not None and not 30 <= temperature <= 43)
    )
    if missing or implausible:
        return {
            "triage_status": "MANUAL REVIEW",
            "reason": "Information is incomplete, implausible, or ambiguous and requires staff correction.",
            "recommended_department": "General Medicine",
            "requires_human_review": True,
            "emergency_alert": False,
            "token_eligible": False,
        }

    concerning_vital = (
        systolic >= 160 or diastolic >= 100 or pulse >= 120 or pulse < 45 or
        temperature >= 39.0 or (age is not None and age >= 65 and systolic >= 150)
    )
    urgent_symptom = any(
        _has_unnegated_term(symptom, flag)
        for symptom in symptoms
        for flag in URGENT_SYMPTOMS
    )
    if concerning_vital or urgent_symptom:
        return {
            "triage_status": "URGENT",
            "reason": "Concerning symptoms or vital signs require prompt clinical assessment.",
            "recommended_department": "General Medicine",
            "requires_human_review": True,
            "emergency_alert": False,
            "token_eligible": False,
        }

    from department_router import recommend_department
    return {
        "triage_status": "ROUTINE",
        "reason": "No emergency red flags or major concerning abnormalities were identified.",
        "recommended_department": recommend_department(symptoms, age),
        "requires_human_review": False,
        "emergency_alert": False,
        "token_eligible": True,
    }
