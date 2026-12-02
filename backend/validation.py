import re
from datetime import timezone
from urllib.parse import urlsplit, urlunsplit

ROLES = {"admin", "user"}
PROJECT_STATUSES = {"planned", "in_progress", "deployed"}
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_BYTES = 72
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def _object(value):
    return value if isinstance(value, dict) else None


def _email(value):
    email = value.strip().lower() if isinstance(value, str) else ""
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        return None
    return email


def _password(value):
    if not isinstance(value, str) or len(value) < MIN_PASSWORD_LENGTH:
        return False
    try:
        return len(value.encode("utf-8")) <= MAX_PASSWORD_BYTES
    except UnicodeEncodeError:
        return False


def validate_registration(value):
    data = _object(value)
    if data is None:
        return None, "Completa los datos de registro."

    full_name = data.get("fullName", "").strip() if isinstance(data.get("fullName"), str) else ""
    email = _email(data.get("email"))
    if not full_name or len(full_name) > 100:
        return None, "El nombre es obligatorio y debe tener hasta 100 caracteres."
    if email is None:
        return None, "Escribe un correo electrónico válido."
    if not _password(data.get("password")):
        return None, (
            f"La contraseña debe tener entre {MIN_PASSWORD_LENGTH} y "
            f"{MAX_PASSWORD_BYTES} bytes UTF-8."
        )
    return {
        "full_name": full_name,
        "email": email,
        "password": data["password"],
    }, None


def validate_password_change(value):
    data = _object(value)
    if data is None:
        return None, "Completa las contraseñas."
    current = data.get("currentPassword")
    new = data.get("newPassword")
    if not isinstance(current, str) or not current:
        return None, "Escribe tu contraseña actual."
    if not _password(new):
        return None, (
            f"La contraseña nueva debe tener entre {MIN_PASSWORD_LENGTH} y "
            f"{MAX_PASSWORD_BYTES} bytes UTF-8."
        )
    if current == new:
        return None, "La contraseña nueva debe ser diferente a la actual."
    return {"current_password": current, "new_password": new}, None


def validate_user_update(value):
    data = _object(value)
    if data is None:
        return None, "Envía los datos de la cuenta."

    full_name = data.get("fullName", "").strip() if isinstance(data.get("fullName"), str) else ""
    email = _email(data.get("email"))
    role = data.get("role")
    is_active = data.get("isActive")
    password = data.get("password")
    if not full_name or len(full_name) > 100:
        return None, "El nombre es obligatorio y debe tener hasta 100 caracteres."
    if email is None:
        return None, "Escribe un correo electrónico válido."
    if not isinstance(role, str) or role not in ROLES:
        return None, "Selecciona un rol válido."
    if not isinstance(is_active, bool):
        return None, "El estado de la cuenta debe ser activo o inactivo."
    if password is not None and password != "" and not _password(password):
        return None, (
            f"La contraseña nueva debe tener entre {MIN_PASSWORD_LENGTH} y "
            f"{MAX_PASSWORD_BYTES} bytes UTF-8."
        )
    return {
        "full_name": full_name,
        "email": email,
        "role": role,
        "is_active": is_active,
        "password": password or None,
    }, None


def validate_project(value):
    data = _object(value)
    if data is None:
        return None, "Envía los datos del proyecto."

    name = data.get("name", "").strip() if isinstance(data.get("name"), str) else ""
    framework = (
        data.get("framework", "").strip()
        if isinstance(data.get("framework"), str)
        else ""
    )
    status = data.get("status", "planned")
    raw_url = data.get("url", "")
    if raw_url is not None and not isinstance(raw_url, str):
        return None, "La URL debe ser texto."
    raw_url = raw_url.strip() if isinstance(raw_url, str) else ""

    if not name or len(name) > 120:
        return None, "El nombre es obligatorio y debe tener hasta 120 caracteres."
    if not framework or len(framework) > 80:
        return None, "El framework es obligatorio y debe tener hasta 80 caracteres."
    if not isinstance(status, str) or status not in PROJECT_STATUSES:
        return None, "Selecciona un estado válido."

    normalized_url = None
    if raw_url:
        if len(raw_url) > 2048:
            return None, "La URL no puede superar 2048 caracteres."
        try:
            parsed = urlsplit(raw_url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise ValueError
            port = parsed.port
            hostname = parsed.hostname.lower()
            if any(character.isspace() for character in hostname):
                raise ValueError
            if ":" in hostname:
                hostname = f"[{hostname}]"
            user_info = ""
            if parsed.username is not None:
                user_info = parsed.username
                if parsed.password is not None:
                    user_info += f":{parsed.password}"
                user_info += "@"
            if port and port != (80 if parsed.scheme == "http" else 443):
                hostname += f":{port}"
            normalized_url = urlunsplit(
                (
                    parsed.scheme.lower(),
                    f"{user_info}{hostname}",
                    parsed.path or "/",
                    parsed.query,
                    parsed.fragment,
                )
            )
        except ValueError:
            return None, "Escribe una URL válida."
    return {
        "name": name,
        "framework": framework,
        "url": normalized_url,
        "status": status,
    }, None


def iso_datetime(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def public_user(user):
    return {
        "id": user.id,
        "fullName": user.full_name,
        "email": user.email,
        "role": user.role,
        "isActive": user.is_active,
        "createdAt": iso_datetime(user.created_at),
    }


def public_project(project):
    return {
        "id": project.id,
        "name": project.name,
        "framework": project.framework,
        "url": project.url,
        "status": project.status,
        "created_at": iso_datetime(project.created_at),
        "updated_at": iso_datetime(project.updated_at),
    }
