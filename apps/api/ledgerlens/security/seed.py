"""Idempotent admin seeding from environment (never logs credentials)."""

from __future__ import annotations

import logging

from sqlalchemy import select

from ..config import get_settings
from ..db import get_sessionmaker
from ..models import User
from .passwords import hash_password, verify_password

logger = logging.getLogger(__name__)


def seed_admin() -> bool:
    """Ensure the configured admin user exists. Returns True when created."""
    settings = get_settings()
    email = (settings.admin_email or "").strip().lower()
    password = settings.admin_password or ""
    if not email or not password:
        return False
    with get_sessionmaker()() as session:
        existing = session.scalars(select(User).where(User.email == email)).first()
        if existing is not None:
            changed = False
            if existing.role != "admin":
                existing.role = "admin"
                changed = True
            if not existing.is_active:
                existing.is_active = True
                changed = True
            if not verify_password(existing.password_hash, password):
                existing.password_hash = hash_password(password)
                changed = True
                logger.info("Rotated admin password hash for %s", email)
            if changed:
                session.commit()
            return False
        user = User(
            email=email,
            password_hash=hash_password(password),
            display_name=settings.admin_display_name or "Administrator",
            role="admin",
            is_active=True,
        )
        session.add(user)
        session.commit()
        logger.info("Seeded admin user %s", email)
        return True
