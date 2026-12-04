ROUTES = {
    "chest pain": "Emergency Department",
    "difficulty breathing": "Emergency Department",
    "shortness of breath": "Pulmonology",
    "severe breathing": "Emergency Department",
    "sweating": "General Medicine",
    "headache": "Neurology",
    "dizziness": "General Medicine",
    "bone injury": "Orthopedics",
    "joint pain": "Orthopedics",
    "skin rash": "Dermatology",
    "fever": "General Medicine",
    "ear pain": "ENT",
    "sore throat": "ENT",
    "cough": "Pulmonology",
    "palpitations": "Cardiology",
    "abdominal pain": "General Medicine",
}


def recommend_department(symptoms, age=None):
    symptoms = symptoms or []
    normalized = [str(s).lower() for s in symptoms]
    try:
        pediatric_age = age is not None and float(age) < 18
    except (TypeError, ValueError):
        pediatric_age = False
    if pediatric_age:
        return "Pediatrics"
    matched_departments = {
        department
        for symptom in normalized
        for route_symptom, department in ROUTES.items()
        if route_symptom in symptom
    }
    if len(matched_departments) == 1:
        return matched_departments.pop()
    return "General Medicine"
