import os
import re
import sqlite3
from datetime import timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import bcrypt
import jwt
from flask import Flask, current_app, g, jsonify, request, send_from_directory
from flask_limiter.errors import RateLimitExceeded
from sqlalchemy import func, select, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix

from .extensions import db, limiter, migrate
from .models import Project, User, utc_now
from .validation import (
    public_project,
    public_user,
    validate_password_change,
    validate_project,
    validate_registration,
    validate_user_update,
)

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_FILES = {
    "index.Html",
    "Basico.Html",
    "Ramas.Html",
    "Frameworks.Html",
    "Dominios.Html",
    "Proyectos.Html",
    "Styles.Css",
    "Scripts.Js",
    "ChecklistProgress.Js",
    "Projects.Js",
}
SESSION_COOKIE = "despliegue_session"
SESSION_MAX_AGE = 60 * 60


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _database_url():
    configured_url = os.getenv("DATABASE_URL")
    if configured_url:
        parts = urlsplit(configured_url)
        if parts.scheme == "postgres":
            return urlunsplit(("postgresql+psycopg", *parts[1:]))
        if parts.scheme == "postgresql":
            return urlunsplit(("postgresql+psycopg", *parts[1:]))
        return configured_url

    required = ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise RuntimeError(f"Faltan variables de base de datos: {', '.join(missing)}")

    query = {}
    if os.getenv("DB_SSL") == "true":
        ca_path = os.getenv("DB_SSL_CA_PATH")
        if not ca_path or not Path(ca_path).is_file():
            raise RuntimeError(
                "DB_SSL_CA_PATH debe señalar a un certificado CA válido cuando DB_SSL=true."
            )
        query = {"sslmode": "verify-full", "sslrootcert": ca_path}

    return URL.create(
        "postgresql+psycopg",
        username=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        host=os.environ["DB_HOST"],
        port=int(os.getenv("DB_PORT", "5432")),
        database=os.environ["DB_NAME"],
        query=query,
    )


def _read_json():
    try:
        body = request.get_json()
    except HTTPException as error:
        if error.code == 413:
            raise
        raise ApiError(400, "El JSON enviado no es válido.") from error
    return body


def _session_cookie_options():
    return {
        "httponly": True,
        "secure": current_app.config["SESSION_COOKIE_SECURE"],
        "samesite": "Strict",
        "path": "/api",
        "max_age": SESSION_MAX_AGE,
    }


def _hash_password(password):
    return bcrypt.hashpw(
        password.encode("utf-8"),
        bcrypt.gensalt(rounds=current_app.config["BCRYPT_ROUNDS"]),
    ).decode("ascii")


def _set_session(response, user):
    token = jwt.encode(
        {
            "sub": str(user.id),
            "sv": user.session_version,
            "exp": utc_now() + timedelta(seconds=SESSION_MAX_AGE),
        },
        current_app.config["JWT_SECRET"],
        algorithm="HS256",
    )
    response.set_cookie(SESSION_COOKIE, token, **_session_cookie_options())
    return response


def _authenticated(handler):
    @wraps(handler)
    def wrapped(*args, **kwargs):
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            return jsonify(error="Inicia sesión para continuar."), 401
        try:
            claims = jwt.decode(
                token,
                current_app.config["JWT_SECRET"],
                algorithms=["HS256"],
            )
        except jwt.InvalidTokenError:
            return jsonify(error="La sesión venció. Inicia sesión de nuevo."), 401

        try:
            subject = claims.get("sub")
            if not isinstance(subject, str) or not subject.isascii() or not subject.isdigit():
                return jsonify(error="La sesión no es válida."), 401
            user_id = int(claims.get("sub", ""))
        except (TypeError, ValueError):
            return jsonify(error="La sesión no es válida."), 401
        if (
            user_id < 1
            or isinstance(claims.get("sv"), bool)
            or not isinstance(claims.get("sv"), int)
        ):
            return jsonify(error="La sesión no es válida."), 401

        user = db.session.get(User, user_id)
        if (
            user is None
            or not user.is_active
            or claims.get("sv") != user.session_version
        ):
            return jsonify(
                error="La sesión no es válida. Inicia sesión de nuevo."
            ), 401
        g.current_user = user
        return handler(*args, **kwargs)

    return wrapped


def _admin_required(handler):
    @wraps(handler)
    def wrapped(*args, **kwargs):
        if g.current_user.role != "admin":
            return jsonify(
                error="Esta acción requiere permisos de administrador."
            ), 403
        return handler(*args, **kwargs)

    return wrapped


def _user_id_from_path(value, label):
    try:
        user_id = int(value)
    except (TypeError, ValueError):
        raise ApiError(400, f"El identificador de {label} no es válido.") from None
    if user_id < 1:
        raise ApiError(400, f"El identificador de {label} no es válido.")
    return user_id


def _lock_user_writes():
    if db.engine.dialect.name == "postgresql":
        db.session.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))


def ensure_bootstrap_admin():
    email = current_app.config["ADMIN_EMAIL"]
    user = db.session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            full_name=email.split("@", 1)[0],
            email=email,
            password_hash=_hash_password(current_app.config["ADMIN_PASSWORD"]),
            role="admin",
        )
        db.session.add(user)
    else:
        user.role = "admin"
        user.updated_at = utc_now()
    db.session.commit()
    return user


def create_app(test_config=None):
    app = Flask(__name__)
    database_uri = (
        test_config["SQLALCHEMY_DATABASE_URI"]
        if test_config and "SQLALCHEMY_DATABASE_URI" in test_config
        else _database_url()
    )
    app.config.from_mapping(
        SQLALCHEMY_DATABASE_URI=database_uri,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        MAX_CONTENT_LENGTH=16 * 1024,
        JWT_SECRET=os.getenv("JWT_SECRET", ""),
        ADMIN_EMAIL=os.getenv("ADMIN_EMAIL", "").strip().lower(),
        ADMIN_PASSWORD=os.getenv("ADMIN_PASSWORD", ""),
        ENVIRONMENT=os.getenv("NODE_ENV", os.getenv("FLASK_ENV", "development")),
        BCRYPT_ROUNDS=12,
    )
    if test_config:
        app.config.update(test_config)
    if not isinstance(app.config["JWT_SECRET"], str) or len(app.config["JWT_SECRET"]) < 32:
        raise RuntimeError("JWT_SECRET debe tener al menos 32 caracteres.")
    if (
        len(app.config["ADMIN_EMAIL"]) > 254
        or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", app.config["ADMIN_EMAIL"])
    ):
        raise RuntimeError("ADMIN_EMAIL debe ser un correo válido.")
    if len(app.config["ADMIN_PASSWORD"]) < 12:
        raise RuntimeError("ADMIN_PASSWORD debe tener al menos 12 caracteres.")
    if len(app.config["ADMIN_PASSWORD"].encode("utf-8")) > 72:
        raise RuntimeError("ADMIN_PASSWORD no puede superar 72 bytes UTF-8.")

    production = app.config["ENVIRONMENT"] == "production"
    app.config["SESSION_COOKIE_SECURE"] = production
    app.config["RATELIMIT_ENABLED"] = not app.config.get("TESTING", False)
    app.config["RATELIMIT_HEADERS_ENABLED"] = True
    app.config["RATELIMIT_STORAGE_URI"] = "memory://"
    app.config["RATELIMIT_DEFAULT"] = []

    if production:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    db.init_app(app)
    migrate.init_app(app, db, directory=str(ROOT / "backend" / "migrations"))
    limiter.init_app(app)

    @app.after_request
    def add_security_headers(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; connect-src 'self'; "
            "form-action 'self'; frame-ancestors 'none'; img-src 'self' data:; "
            "object-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'"
        )
        if production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.errorhandler(ApiError)
    def handle_api_error(error):
        db.session.rollback()
        return jsonify(error=str(error)), error.status

    @app.errorhandler(IntegrityError)
    def handle_integrity_error(error):
        db.session.rollback()
        is_duplicate_email = (
            getattr(error.orig, "sqlstate", None) == "23505"
            or (
                isinstance(error.orig, sqlite3.IntegrityError)
                and "UNIQUE constraint failed: users.email" in str(error.orig)
            )
        )
        if is_duplicate_email:
            return jsonify(error="Ese correo ya está registrado."), 409
        app.logger.error(
            "Error de integridad en la base de datos",
            exc_info=(type(error), error, error.__traceback__),
        )
        return jsonify(error="Error interno del servidor."), 500

    @app.errorhandler(RateLimitExceeded)
    def handle_rate_limit(_):
        message = (
            "Se alcanzó el límite de registros. Inténtalo más tarde."
            if request.endpoint == "register"
            else "Demasiados intentos. Espera 15 minutos e inténtalo de nuevo."
        )
        return jsonify(error=message), 429

    @app.errorhandler(RequestEntityTooLarge)
    def handle_large_request(_):
        return jsonify(error="La solicitud supera el tamaño permitido."), 413

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        if request.path.startswith("/api/"):
            message = (
                "El JSON enviado no es válido."
                if error.code == 400
                else "La solicitud no es válida."
            )
            return jsonify(error=message), error.code
        return error

    @app.errorhandler(Exception)
    def handle_unexpected_error(error):
        db.session.rollback()
        app.logger.exception("Error interno de la aplicación", exc_info=error)
        if request.path.startswith("/api/"):
            return jsonify(error="Error interno del servidor."), 500
        return "Error interno del servidor.", 500

    @app.cli.command("ensure-admin")
    def ensure_admin_command():
        """Create or promote the configured bootstrap administrator."""
        ensure_bootstrap_admin()
        print("Cuenta administradora inicial verificada.")

    @app.get("/api/health")
    def health():
        db.session.execute(text("SELECT 1"))
        return jsonify(status="ok")

    @app.post("/api/auth/register")
    @limiter.limit("5 per hour")
    def register():
        body = _read_json()
        validated, error = validate_registration(body)
        if error:
            raise ApiError(400, error)
        if validated["email"] == app.config["ADMIN_EMAIL"]:
            raise ApiError(
                409,
                "Ese correo está reservado para la cuenta administradora inicial.",
            )
        user = User(
            full_name=validated["full_name"],
            email=validated["email"],
            password_hash=_hash_password(validated["password"]),
            role="user",
        )
        db.session.add(user)
        db.session.commit()
        return jsonify(user=public_user(user)), 201

    @app.post("/api/auth/login")
    @limiter.limit("10 per 15 minutes")
    def login():
        body = _read_json() or {}
        if not isinstance(body, dict):
            body = {}
        email = body.get("email", "")
        email = email.strip().lower() if isinstance(email, str) else ""
        password = body.get("password", "")
        password = password if isinstance(password, str) else ""
        if not email or not password:
            raise ApiError(400, "Escribe tu correo y contraseña.")

        user = db.session.scalar(select(User).where(User.email == email))
        matches = False
        if user is not None:
            try:
                matches = bcrypt.checkpw(
                    password.encode("utf-8"),
                    user.password_hash.encode("ascii"),
                )
            except ValueError:
                matches = False
        if not matches or not user.is_active:
            raise ApiError(401, "Correo o contraseña incorrectos.")
        return _set_session(jsonify(user=public_user(user)), user)

    @app.post("/api/auth/logout")
    def logout():
        response = app.make_response(("", 204))
        response.delete_cookie(
            SESSION_COOKIE,
            path="/api",
            secure=production,
            httponly=True,
            samesite="Strict",
        )
        return response

    @app.get("/api/auth/me")
    @_authenticated
    def current_user():
        return jsonify(user=public_user(g.current_user))

    @app.post("/api/auth/change-password")
    @_authenticated
    def change_password():
        validated, error = validate_password_change(_read_json())
        if error:
            raise ApiError(400, error)
        user = db.session.get(User, g.current_user.id)
        if user is None or not bcrypt.checkpw(
            validated["current_password"].encode("utf-8"),
            user.password_hash.encode("ascii"),
        ):
            raise ApiError(401, "La contraseña actual es incorrecta.")

        user.password_hash = _hash_password(validated["new_password"])
        user.session_version += 1
        user.updated_at = utc_now()
        db.session.commit()
        return _set_session(jsonify(user=public_user(user)), user)

    @app.get("/api/users")
    @_authenticated
    @_admin_required
    def list_users():
        users = db.session.scalars(
            select(User).order_by(User.created_at.desc(), User.id.desc())
        ).all()
        return jsonify(users=[public_user(user) for user in users])

    @app.post("/api/users")
    @_authenticated
    @_admin_required
    def create_user():
        body = _read_json()
        validated, error = validate_registration(body)
        if error:
            raise ApiError(400, error)
        role = body.get("role", "user") if isinstance(body, dict) else "user"
        if not isinstance(role, str) or role not in {"user", "admin"}:
            raise ApiError(400, "Selecciona un rol válido.")
        if validated["email"] == app.config["ADMIN_EMAIL"] and role != "admin":
            raise ApiError(400, "La cuenta administradora inicial debe conservar su rol.")
        user = User(
            full_name=validated["full_name"],
            email=validated["email"],
            password_hash=_hash_password(validated["password"]),
            role=role,
        )
        db.session.add(user)
        db.session.commit()
        return jsonify(user=public_user(user)), 201

    @app.put("/api/users/<user_id>")
    @_authenticated
    @_admin_required
    def update_user(user_id):
        target_id = _user_id_from_path(user_id, "usuario")
        validated, error = validate_user_update(_read_json())
        if error:
            raise ApiError(400, error)
        actor = g.current_user
        if target_id == actor.id and (
            validated["role"] != actor.role
            or validated["is_active"] != actor.is_active
        ):
            raise ApiError(409, "No puedes cambiar tu propio rol ni desactivar tu cuenta.")
        if target_id == actor.id and validated["password"]:
            raise ApiError(400, "Usa la sección de cambio de contraseña de tu cuenta.")
        if (
            validated["email"] == app.config["ADMIN_EMAIL"]
            and validated["role"] != "admin"
        ):
            raise ApiError(400, "La cuenta administradora inicial debe conservar su rol.")

        _lock_user_writes()
        user = db.session.scalar(
            select(User).where(User.id == target_id).with_for_update()
        )
        if user is None:
            raise ApiError(404, "No se encontró esa cuenta.")
        remains_active_admin = (
            validated["role"] == "admin" and validated["is_active"]
        )
        if user.role == "admin" and user.is_active and not remains_active_admin:
            active_admins = db.session.scalar(
                select(func.count()).select_from(User).where(
                    User.role == "admin",
                    User.is_active.is_(True),
                )
            )
            if active_admins <= 1:
                raise ApiError(409, "Debe quedar al menos un administrador activo.")

        changes_session = (
            bool(validated["password"]) or user.is_active != validated["is_active"]
        )
        user.full_name = validated["full_name"]
        user.email = validated["email"]
        user.role = validated["role"]
        user.is_active = validated["is_active"]
        if validated["password"]:
            user.password_hash = _hash_password(validated["password"])
        if changes_session:
            user.session_version += 1
        user.updated_at = utc_now()
        db.session.commit()
        return jsonify(user=public_user(user))

    @app.delete("/api/users/<user_id>")
    @_authenticated
    @_admin_required
    def delete_user(user_id):
        target_id = _user_id_from_path(user_id, "usuario")
        if target_id == g.current_user.id:
            raise ApiError(
                409,
                "No puedes eliminar la cuenta con la que iniciaste sesión.",
            )
        _lock_user_writes()
        user = db.session.scalar(
            select(User).where(User.id == target_id).with_for_update()
        )
        if user is None:
            raise ApiError(404, "No se encontró esa cuenta.")
        if user.role == "admin" and user.is_active:
            active_admins = db.session.scalar(
                select(func.count()).select_from(User).where(
                    User.role == "admin",
                    User.is_active.is_(True),
                )
            )
            if active_admins <= 1:
                raise ApiError(
                    409,
                    "No puedes eliminar al último administrador activo.",
                )
        db.session.delete(user)
        db.session.commit()
        return "", 204

    @app.get("/api/projects")
    @_authenticated
    def list_projects():
        projects = db.session.scalars(
            select(Project)
            .where(Project.owner_id == g.current_user.id)
            .order_by(Project.created_at.desc(), Project.id.desc())
        ).all()
        return jsonify(projects=[public_project(project) for project in projects])

    @app.post("/api/projects")
    @_authenticated
    def create_project():
        validated, error = validate_project(_read_json())
        if error:
            raise ApiError(400, error)
        project = Project(owner_id=g.current_user.id, **validated)
        db.session.add(project)
        db.session.commit()
        return jsonify(project=public_project(project)), 201

    @app.put("/api/projects/<project_id>")
    @_authenticated
    def update_project(project_id):
        target_id = _user_id_from_path(project_id, "proyecto")
        validated, error = validate_project(_read_json())
        if error:
            raise ApiError(400, error)
        project = db.session.scalar(
            select(Project).where(
                Project.id == target_id,
                Project.owner_id == g.current_user.id,
            )
        )
        if project is None:
            raise ApiError(404, "No se encontró ese proyecto.")
        for field, value in validated.items():
            setattr(project, field, value)
        project.updated_at = utc_now()
        db.session.commit()
        return jsonify(project=public_project(project))

    @app.delete("/api/projects/<project_id>")
    @_authenticated
    def delete_project(project_id):
        target_id = _user_id_from_path(project_id, "proyecto")
        project = db.session.scalar(
            select(Project).where(
                Project.id == target_id,
                Project.owner_id == g.current_user.id,
            )
        )
        if project is None:
            raise ApiError(404, "No se encontró ese proyecto.")
        db.session.delete(project)
        db.session.commit()
        return "", 204

    @app.get("/")
    def home():
        return send_from_directory(ROOT, "index.Html")

    @app.get("/<path:asset>")
    def frontend_asset(asset):
        if asset not in FRONTEND_FILES:
            raise ApiError(404, "No se encontró ese recurso.")
        return send_from_directory(ROOT, asset)

    return app
