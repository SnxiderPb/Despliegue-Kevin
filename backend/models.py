from datetime import datetime, timezone

from .extensions import db


def utc_now():
    return datetime.now(timezone.utc)


class User(db.Model):
    __tablename__ = "users"
    __table_args__ = (
        db.CheckConstraint("role IN ('admin', 'user')", name="users_role_allowed"),
    )

    id = db.Column(db.Integer, db.Identity(always=False), primary_key=True)
    full_name = db.Column(
        db.String(100),
        nullable=False,
        default="",
        server_default="",
    )
    email = db.Column(db.String(254), nullable=False, unique=True)
    password_hash = db.Column(db.Text, nullable=False)
    role = db.Column(
        db.String(20),
        nullable=False,
        default="user",
        server_default="user",
    )
    is_active = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
        server_default=db.true(),
    )
    session_version = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=db.func.now(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=db.func.now(),
    )


class Project(db.Model):
    __tablename__ = "projects"
    __table_args__ = (
        db.CheckConstraint(
            "status IN ('planned', 'in_progress', 'deployed')",
            name="projects_status_check",
        ),
    )

    id = db.Column(db.Integer, db.Identity(always=False), primary_key=True)
    owner_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = db.Column(db.String(120), nullable=False)
    framework = db.Column(db.String(80), nullable=False)
    url = db.Column(db.Text)
    status = db.Column(
        db.String(20),
        nullable=False,
        default="planned",
        server_default="planned",
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=db.func.now(),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=db.func.now(),
    )


db.Index(
    "projects_owner_created_idx",
    Project.owner_id,
    Project.created_at.desc(),
    Project.id.desc(),
)
