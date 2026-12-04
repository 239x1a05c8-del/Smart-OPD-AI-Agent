from symptom_extractor import extract_patient_info


def test_extract_ravi_description():
    text = "Patient name is Ravi, age 55. He is experiencing chest pain, sweating and difficulty breathing. BP is 160/100, pulse is 115 and temperature is 37.2 degrees Celsius."
    result = extract_patient_info(text)
    assert result["name"] == "Ravi"
    assert result["age"] == 55
    assert "chest pain" in result["symptoms"]
    assert "sweating" in result["symptoms"]
    assert "difficulty breathing" in result["symptoms"]
    assert result["blood_pressure"] == {"systolic": 160, "diastolic": 100}
    assert result["pulse"] == 115
    assert result["temperature"] == 37.2


def test_missing_fields_are_identified():
    result = extract_patient_info("A patient feels dizzy.")
    assert "name" in result["missing_fields"]
    assert "age" in result["missing_fields"]
    assert "blood pressure" in result["missing_fields"]


def test_extracts_lowercase_patient_name():
    result = extract_patient_info("Patient name is umesh, age 21. He has a cough.")
    assert result["name"] == "umesh"
    assert result["age"] == 21


def test_negated_breathing_difficulty_is_not_extracted_as_a_symptom():
    result = extract_patient_info(
        "Patient name is Ravi, age 55. No breathing difficulty reported; has a cough."
    )
    assert "breathing difficulty" not in result["symptoms"]
    assert "cough" in result["symptoms"]


def test_extracts_additional_emergency_red_flag_phrases():
    result = extract_patient_info("Patient cannot breathe and has a severe allergic reaction.")
    assert "cannot breathe" in result["symptoms"]
    assert "severe allergic reaction" in result["symptoms"]
