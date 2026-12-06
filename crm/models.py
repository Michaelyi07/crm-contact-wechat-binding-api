"""SQLAlchemy 2 models.

Unified business-table conventions from the ticket, applied verbatim to both
tables: id (UUID), org_id, site_id, created_at, created_by, updated_at,
deleted_at (soft delete).

Uniqueness invariant for the binding endpoints lives in the database as a
partial unique index (see alembic/versions/0001_contacts_and_change_history.py):

    uq_crm_contacts_org_unionid_bound
      ON (org_id, wechat_unionid)
      WHERE wechat_bind_status = 'bound' AND deleted_at IS NULL

so a duplicate bind fails even under concurrent requests, and revoked /
soft-deleted rows leave the index freeing the unionid for re-binding.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

BIND_STATUS_UNBOUND = "unbound"
BIND_STATUS_BOUND = "bound"
BIND_STATUS_REVOKED = "revoked"

BINDABLE_FIELDS = ("company_id", "name", "title", "mobile", "email",
                   "member_identity")
# Fields that can never be set to null through PATCH.
NON_NULLABLE_FIELDS = ("company_id", "name")
# Per the ticket: these three must never be modifiable through PATCH.
WECHAT_IMMUTABLE_FIELDS = ("wechat_unionid", "wechat_openid",
                           "wechat_bind_status")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class BaseColumnsMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),
                                              nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),
                                               nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),
                                                  nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
        onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None)


class Contact(BaseColumnsMixin, Base):
    __tablename__ = "crm_contacts"

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    mobile: Mapped[str | None] = mapped_column(String(50), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    member_identity: Mapped[str | None] = mapped_column(String(100),
                                                        nullable=True)

    wechat_unionid: Mapped[str | None] = mapped_column(String(128),
                                                       nullable=True)
    wechat_openid: Mapped[str | None] = mapped_column(String(128),
                                                      nullable=True)
    wechat_bind_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=BIND_STATUS_UNBOUND)
    wechat_bound_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None)

    __table_args__ = (
        Index("uq_crm_contacts_org_unionid_bound",
              "org_id", "wechat_unionid",
              unique=True,
              postgresql_where=text(
                  "wechat_bind_status = 'bound' AND deleted_at IS NULL")),
    )


class ContactChangeHistory(BaseColumnsMixin, Base):
    """Change-history audit trail. Original wechat_unionid / wechat_openid
    values survive only here after an unbind, per the ticket."""
    __tablename__ = "crm_contact_change_history"

    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("crm_contacts.id", ondelete="CASCADE"),
        nullable=False, index=True)
    change_type: Mapped[str] = mapped_column(String(40), nullable=False)
    old_values: Mapped[dict[str, Any] | None] = mapped_column(JSONB,
                                                              nullable=True)
    new_values: Mapped[dict[str, Any] | None] = mapped_column(JSONB,
                                                              nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
