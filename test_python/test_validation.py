from backend.validation import (
    validate_password_change,
    validate_project,
    validate_registration,
    validate_user_update,
)


def test_registration_normalizes_and_rejects_bad_credentials():
    data, error = validate_registration(
        {
            "fullName": "  Ana Pérez ",
            "email": " ANA@example.com ",
            "password": "a-strong-password",
            "role": "admin",
        }
    )
    assert error is None
    assert data == {
        "full_name": "Ana Pérez",
        "email": "ana@example.com",
        "password": "a-strong-password",
    }

    assert validate_registration(None)[0] is None
    assert validate_registration(
        {"fullName": "", "email": "invalid", "password": "short"}
    )[0] is None
    assert validate_registration(
        {
            "fullName": "Ana",
            "email": "ana@example.com",
            "password": "a" * 71 + "ñ",
        }
    )[0] is None


def test_account_update_and_password_change_validation():
    data, error = validate_user_update(
        {
            "fullName": "Ana",
            "email": "ANA@example.com",
            "role": "admin",
            "isActive": True,
            "password": "",
        }
    )
    assert error is None
    assert data["email"] == "ana@example.com"
    assert data["password"] is None
    assert validate_user_update(
        {
            "fullName": "Ana",
            "email": "ana@example.com",
            "role": "owner",
            "isActive": True,
        }
    )[0] is None
    assert validate_user_update(
        {
            "fullName": "Ana",
            "email": "ana@example.com",
            "role": [],
            "isActive": True,
        }
    )[0] is None
    assert validate_user_update(
        {
            "fullName": "Ana",
            "email": "ana@example.com",
            "role": "user",
            "isActive": "false",
        }
    )[0] is None
    assert validate_password_change(
        {"currentPassword": "old-password", "newPassword": "new-password-123"}
    )[0] is not None
    assert validate_password_change(
        {"currentPassword": "same-password", "newPassword": "same-password"}
    )[0] is None


def test_project_validation_normalizes_urls_and_rejects_bad_values():
    data, error = validate_project(
        {
            "name": " Project ",
            "framework": " Vite ",
            "url": "https://example.com",
        }
    )
    assert error is None
    assert data["name"] == "Project"
    assert data["status"] == "planned"

    assert validate_project(None)[0] is None
    assert validate_project(
        {"name": "Project", "framework": "Vite", "url": "javascript:alert(1)"}
    )[0] is None
    assert validate_project(
        {"name": "Project", "framework": "Vite", "status": []}
    )[0] is None
