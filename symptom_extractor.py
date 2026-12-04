import re


def extract_patient_info(text):
    text = "" if text is None else str(text).strip()
    low = text.lower()
    result = {
        "name": None, "age": None, "symptoms": [],
        "blood_pressure": {"systolic": None, "diastolic": None},
        "pulse": None, "temperature": None,
        "missing_fields": [],
    }

    name_match = re.search(
        r"\b(?:patient\s+)?name\s*(?:(?:is|:)\s*|\s+)([^,.;\n]+)",
        text,
        re.IGNORECASE,
    )
    if name_match:
        name = re.split(
            r"\b(?:age|aged|with|who|has|reports?|is experiencing)\b",
            name_match.group(1),
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0].strip()
        result["name"] = name or None

    age_match = re.search(r"\b(?:age\s*(?:is|:)?|aged?|years?\s*old)\s*(\d{1,3})\b", low)
    if not age_match:
        age_match = re.search(r"\b(\d{1,3})\s*(?:years?|yrs)\s*old\b", low)
    if age_match:
        result["age"] = int(age_match.group(1))

    bp_match = re.search(r"\b(?:bp|blood pressure)\s*(?:is|:)?\s*(\d{2,3})\s*/\s*(\d{2,3})", low)
    if bp_match:
        result["blood_pressure"] = {"systolic": int(bp_match.group(1)), "diastolic": int(bp_match.group(2))}

    pulse_match = re.search(r"\b(?:pulse(?: rate)?|heart rate)\s*(?:is|:)?\s*(\d{2,3})", low)
    if pulse_match:
        result["pulse"] = int(pulse_match.group(1))

    temp_match = re.search(r"\b(?:temperature|temp|fever)\s*(?:is|:)?\s*(\d{2,3}(?:\.\d+)?)\s*(?:degrees?\s*c(?:elsius)?|°c|c\b)?", low)
    if temp_match:
        result["temperature"] = float(temp_match.group(1))
    elif re.search(r"\bfever\b", low):
        result["temperature"] = None

    symptom_terms = (
        "chest pain", "sweating", "difficulty breathing", "severe breathing difficulty",
        "cannot breathe", "severe allergic reaction", "anaphylaxis",
        "breathing difficulty", "shortness of breath", "cough", "fever", "headache",
        "dizziness", "unconscious", "fainted", "stroke", "facial droop", "slurred speech",
        "severe bleeding", "uncontrolled bleeding", "seizure", "convulsion", "nausea", "vomiting",
        "abdominal pain", "bone injury", "skin rash", "joint pain", "ear pain",
        "sore throat", "body ache", "palpitations", "weakness", "high fever",
        "persistent vomiting", "severe headache", "severe abdominal pain",
        "dehydration", "confusion", "fainting", "blood in stool", "severe injury",
    )
    found = []
    for term in symptom_terms:
        for match in re.finditer(re.escape(term), low):
            clause_start = max(
                low.rfind(".", 0, match.start()),
                low.rfind(";", 0, match.start()),
                low.rfind(",", 0, match.start()),
                low.rfind("\n", 0, match.start()),
            ) + 1
            preceding = low[clause_start:match.start()].strip()
            negated = re.search(
                r"\b(?:no|not|denies?|denied|without|negative for|does not have|doesn't have)"
                r"\b(?:[\w'-]+\s+){0,2}$",
                preceding,
            )
            if not negated:
                if term not in found:
                    found.append(term)
                break
    result["symptoms"] = found

    for key, value in (
        ("name", result["name"]),
        ("age", result["age"]),
        ("symptoms", result["symptoms"]),
        ("blood pressure", result["blood_pressure"]["systolic"]),
        ("pulse", result["pulse"]),
        ("temperature", result["temperature"]),
    ):
        if value is None or value == []:
            result["missing_fields"].append(key)
    return result
