import re


def valid_phone(phone):
    return len(re.sub(r"\D", "", phone or "")) >= 10


def test_invalid_phone():
    assert valid_phone("123") is False


def test_valid_phone():
    assert valid_phone("+91 98765 43210") is True
