import pytest

from jarvis.gateway.api.auth import check_password


@pytest.mark.parametrize(
    "expected,candidate,result",
    [
        ("password123", "password123", True),
        ("password123", "wrong", False),
        ("пароль123", "пароль123", True),
        ("пароль123", "неверный", False),
        ("password123", "пароль123", False),
        ("пароль123", "password123", False),
        ("", "", False),
    ],
)
def test_password_comparison(
    monkeypatch, expected, candidate, result
):
    monkeypatch.setenv("JARVIS_PASSWORD", expected)

    assert check_password(candidate) is result
