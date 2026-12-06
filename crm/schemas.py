"""Pydantic schemas for the contact endpoints.

PATCH rules (per ticket):
- `updated_at` is REQUIRED and acts as the optimistic-lock token.
- `wechat_unionid` / `wechat_openid` / `wechat_bind_status` are immutable via
  PATCH; carrying any of them must fail with 422 before any session work.
  The guard lives in the service layer (crm/services/contact_service.py) and
  is additionally mirrored in the schema so plain request-body validation
  rejects them too.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from .models import BINDABLE_FIELDS, BIND_STATUS_BOUND, BIND_STATUS_UNBOUND, \
    BIND_STATUS_REVOKED, WECHAT_IMMUTABLE_FIELDS


class ContactCreate(BaseModel):
    company_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    title: str | None = Field(default=None, max_length=200)
    # Light format validation: optional leading +, digits with separators.
    mobile: str | None = Field(default=None, max_length=50,
                               pattern=r"^\+?[0-9][0-9\-\s]{1,30}$")
    email: EmailStr | None = None
    member_identity: str | None = Field(default=None, max_length=100)


class ContactPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    title: str | None = Field(default=None, max_length=200)
    mobile: str | None = Field(default=None, max_length=50,
                               pattern=r"^\+?[0-9][0-9\-\s]{1,30}$")
    email: EmailStr | None = None
    member_identity: str | None = Field(default=None, max_length=100)
    updated_at: datetime  # optimistic-lock token, required

    @model_validator(mode="before")
    @classmethod
    def reject_wechat_immutable_fields(cls, data: dict) -> dict:
        carried = [k for k in WECHAT_IMMUTABLE_FIELDS
                   if isinstance(data, dict) and k in data]
        if carried:
            # Schema-level first line of defence; the service layer raises the
            # same typed error to keep behaviour identical for callers.
            from .errors import CRMError
            raise CRMError(
                status_code=422,
                code="CRM_IMMUTABLE_FIELD",
                message="WeChat identity fields cannot be modified via PATCH.",
                details={"fields": carried},
            )
        return data


class WechatBindingCreate(BaseModel):
    unionid: str = Field(min_length=1, max_length=128)
    openid: str = Field(min_length=1, max_length=128)


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    site_id: uuid.UUID
    company_id: uuid.UUID
    name: str
    title: str | None
    mobile: str | None
    email: str | None
    member_identity: str | None
    wechat_unionid: str | None
    wechat_openid: str | None
    wechat_bind_status: str
    wechat_bound_at: datetime | None
    created_at: datetime
    created_by: uuid.UUID
    updated_at: datetime
    deleted_at: datetime | None
