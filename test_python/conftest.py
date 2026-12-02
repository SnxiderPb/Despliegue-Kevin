import pytest
from sqlalchemy import event

from backend.app import create_app, ensure_bootstrap_admin
from backend.extensions import db


@pytest.fixture
def app():
    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "TESTING": True,
            "JWT_SECRET": "integration-test-secret-with-at-least-32-characters",
            "ADMIN_EMAIL": "admin@example.test",
            "ADMIN_PASSWORD": "integration-admin-password",
            "BCRYPT_ROUNDS": 4,
        }
    )
    with app.app_context():
        event.listen(
            db.engine,
            "connect",
            lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"),
        )
        db.create_all()
        ensure_bootstrap_admin()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client(use_cookies=False)


def register(client, email, password="member-password-123", **extra):
    return client.post(
        "/api/auth/register",
        json={
            "fullName": "Member Test",
            "email": email,
            "password": password,
            **extra,
        },
    )


def login(client, email="admin@example.test", password="integration-admin-password"):
    response = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200
    return response.headers["Set-Cookie"].split(";", 1)[0]


def authenticated(cookie):
    return {"Cookie": cookie}
