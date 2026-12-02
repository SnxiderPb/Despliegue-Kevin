from .conftest import authenticated, login, register


def test_health_registration_and_login_contract(client):
    assert client.get("/api/health").json == {"status": "ok"}
    assert client.get("/api/projects").status_code == 401

    assert register(client, "member@example.test", password="short").status_code == 400
    reserved = register(client, " ADMIN@example.test ")
    assert reserved.status_code == 409

    response = register(client, " MEMBER@example.test ", role="admin")
    assert response.status_code == 201
    user = response.json["user"]
    assert user["email"] == "member@example.test"
    assert user["role"] == "user"
    assert "password_hash" not in user
    assert register(client, "member@example.test").status_code == 409

    invalid_login = client.post(
        "/api/auth/login",
        json={"email": "member@example.test", "password": "wrong-password"},
    )
    assert invalid_login.status_code == 401
    assert invalid_login.json == {"error": "Correo o contraseña incorrectos."}

    logged_in = client.post(
        "/api/auth/login",
        json={"email": " ADMIN@example.test ", "password": "integration-admin-password"},
    )
    assert logged_in.status_code == 200
    cookie = logged_in.headers["Set-Cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=Strict" in cookie
    assert "Path=/api" in cookie

    admin_cookie = cookie.split(";", 1)[0]
    users = client.get("/api/users", headers=authenticated(admin_cookie))
    assert users.status_code == 200
    assert len(users.json["users"]) == 2
    assert all("passwordHash" not in user for user in users.json["users"])


def test_projects_are_private_and_crud_works(client):
    register(client, "member@example.test")
    member_cookie = login(
        client,
        email="member@example.test",
        password="member-password-123",
    )
    admin_cookie = login(client)

    assert client.get(
        "/api/users",
        headers=authenticated(member_cookie),
    ).status_code == 403

    created = client.post(
        "/api/projects",
        headers=authenticated(member_cookie),
        json={
            "name": "Proyecto privado",
            "framework": "HTML/CSS/JS",
            "url": "https://example.com",
        },
    )
    assert created.status_code == 201
    project = created.json["project"]
    assert project["status"] == "planned"
    assert project["url"] == "https://example.com/"
    assert client.get(
        "/api/projects",
        headers=authenticated(admin_cookie),
    ).json == {"projects": []}

    foreign_update = client.put(
        f"/api/projects/{project['id']}",
        headers=authenticated(admin_cookie),
        json={"name": "No autorizado", "framework": "Vite"},
    )
    assert foreign_update.status_code == 404

    updated = client.put(
        f"/api/projects/{project['id']}",
        headers=authenticated(member_cookie),
        json={
            "name": "Proyecto actualizado",
            "framework": "Vite",
            "url": "",
            "status": "in_progress",
        },
    )
    assert updated.status_code == 200
    assert updated.json["project"]["status"] == "in_progress"

    deleted = client.delete(
        f"/api/projects/{project['id']}",
        headers=authenticated(member_cookie),
    )
    assert deleted.status_code == 204
    assert client.get(
        "/api/projects",
        headers=authenticated(member_cookie),
    ).json == {"projects": []}


def test_password_change_revokes_old_session(client):
    cookie = login(client)
    changed = client.post(
        "/api/auth/change-password",
        headers=authenticated(cookie),
        json={
            "currentPassword": "integration-admin-password",
            "newPassword": "new-integration-password",
        },
    )
    assert changed.status_code == 200
    new_cookie = changed.headers["Set-Cookie"].split(";", 1)[0]

    assert client.get(
        "/api/auth/me",
        headers=authenticated(cookie),
    ).status_code == 401
    assert client.get(
        "/api/auth/me",
        headers=authenticated(new_cookie),
    ).status_code == 200
    assert client.post(
        "/api/auth/login",
        json={
            "email": "admin@example.test",
            "password": "integration-admin-password",
        },
    ).status_code == 401


def test_admin_manages_users_and_protects_last_admin(client):
    admin_cookie = login(client)

    create = client.post(
        "/api/users",
        headers=authenticated(admin_cookie),
        json={
            "fullName": "Managed User",
            "email": "managed@example.test",
            "password": "managed-user-password",
        },
    )
    assert create.status_code == 201
    managed_id = create.json["user"]["id"]
    managed_cookie = login(
        client,
        "managed@example.test",
        "managed-user-password",
    )

    update = client.put(
        f"/api/users/{managed_id}",
        headers=authenticated(admin_cookie),
        json={
            "fullName": "Updated User",
            "email": "updated@example.test",
            "role": "user",
            "isActive": True,
            "password": "updated-user-password",
        },
    )
    assert update.status_code == 200
    assert update.json["user"]["fullName"] == "Updated User"
    assert client.get(
        "/api/auth/me",
        headers=authenticated(managed_cookie),
    ).status_code == 401

    managed_cookie = login(
        client,
        "updated@example.test",
        "updated-user-password",
    )
    deactivated = client.put(
        f"/api/users/{managed_id}",
        headers=authenticated(admin_cookie),
        json={
            "fullName": "Updated User",
            "email": "updated@example.test",
            "role": "user",
            "isActive": False,
        },
    )
    assert deactivated.status_code == 200
    assert client.get(
        "/api/auth/me",
        headers=authenticated(managed_cookie),
    ).status_code == 401

    assert client.put(
        "/api/users/1",
        headers=authenticated(admin_cookie),
        json={
            "fullName": "Admin",
            "email": "admin@example.test",
            "role": "user",
            "isActive": True,
        },
    ).status_code == 409
    assert client.delete(
        "/api/users/1",
        headers=authenticated(admin_cookie),
    ).status_code == 409
    assert client.delete(
        f"/api/users/{managed_id}",
        headers=authenticated(admin_cookie),
    ).status_code == 204
