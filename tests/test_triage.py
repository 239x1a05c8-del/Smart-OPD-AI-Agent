import pytest

from triage_agent import assess_patient
from department_router import recommend_department


def complete_patient(symptoms):
    return {
        "age": 30,
        "symptoms": symptoms,
        "blood_pressure": {"systolic": 118, "diastolic": 76},
        "pulse": 72,
        "temperature": 36.8,
    }


def test_routine_patient():
    result = assess_patient(complete_patient(["mild cough"]))
    assert result["triage_status"] == "ROUTINE"
    assert result["token_eligible"] is True


def test_emergency_patient():
    result = assess_patient(complete_patient(["chest pain", "sweating", "difficulty breathing"]))
    assert result["triage_status"] == "EMERGENCY"
    assert result["emergency_alert"] is True
    assert result["token_eligible"] is False


def test_missing_vitals():
    result = assess_patient({
        "age": 40, "symptoms": ["cough"],
        "blood_pressure": {"systolic": None, "diastolic": None},
        "pulse": None, "temperature": 37.0,
    })
    assert result["triage_status"] == "MANUAL REVIEW"
    assert result["token_eligible"] is False


def test_ambiguous_symptoms():
    result = assess_patient({
        "age": 35, "symptoms": [],
        "blood_pressure": {"systolic": 120, "diastolic": 80},
        "pulse": 75, "temperature": 37.0,
    })
    assert result["triage_status"] == "MANUAL REVIEW"


def test_emergency_without_specialist():
    result = assess_patient(complete_patient(["severe breathing difficulty"]))
    assert result["triage_status"] == "EMERGENCY"
    assert result["recommended_department"] == "Emergency Department"


def test_unknown_symptom_requires_manual_review():
    data = complete_patient(["unrecognized rash syndrome"])
    data["name"] = "Test Patient"
    result = assess_patient(data)
    assert result["triage_status"] == "MANUAL REVIEW"


def test_missing_extracted_name_requires_manual_review():
    data = complete_patient(["cough"])
    data["name"] = None
    result = assess_patient(data)
    assert result["triage_status"] == "MANUAL REVIEW"


def test_emergency_red_flag_precedes_invalid_age_and_missing_vitals():
    result = assess_patient({
        "age": 130,
        "symptoms": ["chest pain"],
        "blood_pressure": {"systolic": None, "diastolic": None},
        "pulse": None,
        "temperature": None,
    })
    assert result["triage_status"] == "EMERGENCY"
    assert result["emergency_alert"] is True
    assert result["token_eligible"] is False


def test_negated_red_flag_does_not_trigger_emergency():
    result = assess_patient(complete_patient(["no chest pain", "mild cough"]))
    assert result["triage_status"] == "ROUTINE"
    assert result["token_eligible"] is True


def test_emergency_phrase_is_not_hidden_by_unrecognized_age_type():
    data = complete_patient(["difficulty breathing"])
    data["age"] = "not recorded"
    result = assess_patient(data)
    assert result["triage_status"] == "EMERGENCY"


def test_shortness_of_breath_is_an_emergency_red_flag():
    result = assess_patient(complete_patient(["shortness of breath"]))
    assert result["triage_status"] == "EMERGENCY"
    assert result["token_eligible"] is False


@pytest.mark.parametrize(
    "blood_pressure",
    [
        {"systolic": 220, "diastolic": None},
        {"systolic": None, "diastolic": 130},
    ],
)
def test_extreme_single_blood_pressure_value_triggers_emergency(blood_pressure):
    data = complete_patient(["mild cough"])
    data["blood_pressure"] = blood_pressure
    result = assess_patient(data)
    assert result["triage_status"] == "EMERGENCY"
    assert result["emergency_alert"] is True
    assert result["token_eligible"] is False


def test_department_routing_is_not_input_order_dependent():
    symptoms = ["headache", "fever", "cough"]
    assert recommend_department(symptoms) == "General Medicine"
    assert recommend_department(list(reversed(symptoms))) == "General Medicine"
    assert recommend_department(["mild cough"]) == "Pulmonology"
