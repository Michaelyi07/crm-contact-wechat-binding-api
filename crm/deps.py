"""Login-context dependencies (S2-IAM stubs).

The ticket says: org_id comes from the login context; permission codes
crm.contact.read / crm.contact.write / crm.contact.delete apply to the CRUD
endpoints and crm.contact.wechat_bind to the two internal binding endpoints
(service-caller-only); when IAM is not ready, stub dependencies are allowed.

This module is that stub. Every stub decision is marked in STUB DECISIONS in
the README ("IAM integration points") — swapping this module for the real IAM
dependency is the only integration change needed.

Stub behaviour:
- Identity is read from headers: X-Org-Id / X-Site-Id / X-User-Id
  (UUIDs). Missing headers fall back to fixed fictional defaults so local
  runs work without IAM; the real IAM dependency replaces this entirely.
- Permission codes: the stub grants all four codes. The check itself
  (`require_permission`) is real: it raises 403 CRM_FORBIDDEN when the
  identity lacks the code, so enforcing logic is testable pre-IAM.
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field

from fastapi import Header

from .errors import CRMError

PERM_CONTACT_READ = "crm.contact.read"
PERM_CONTACT_WRITE = "crm.contact.write"
PERM_CONTACT_DELETE = "crm.contact.delete"
PERM_WECHAT_BIND = "crm.contact.wechat_bind"

ALL_KNOWN_PERMISSIONS = (PERM_CONTACT_READ, PERM_CONTACT_WRITE,
                         PERM_CONTACT_DELETE, PERM_WECHAT_BIND)

# Fictional fixed identities (fabricated data only, per the ticket).
DEFAULT_ORG_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
DEFAULT_SITE_ID = uuid.UUID("00000000-0000-4000-8000-000000000002")
DEFAULT_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000003")
SERVICE_CALLER_ID = uuid.UUID("00000000-0000-4000-8000-000000000004")


@dataclass
class Identity:
    org_id: uuid.UUID
    site_id: uuid.UUID
    user_id: uuid.UUID
    permissions: set[str] = field(default_factory=set)

    def has(self, permission: str) -> bool:
        return permission in self.permissions


def get_identity(
    x_org_id: uuid.UUID | None = Header(default=None),
    x_site_id: uuid.UUID | None = Header(default=None),
    x_user_id: uuid.UUID | None = Header(default=None),
) -> Identity:
    """Login context stub: org_id always derives from the login context,
    never from the request body."""
    return Identity(
        org_id=x_org_id or DEFAULT_ORG_ID,
        site_id=x_site_id or DEFAULT_SITE_ID,
        user_id=x_user_id or DEFAULT_USER_ID,
        permissions=set(ALL_KNOWN_PERMISSIONS),
    )


def get_service_identity(
    x_org_id: uuid.UUID | None = Header(default=None),
    x_site_id: uuid.UUID | None = Header(default=None),
    x_service_token: str | None = Header(default=None),
) -> Identity:
    """Service-caller identity for the internal binding endpoints.

    The "service callers only" rule has a real code-level mechanism here:
    callers must present the shared service token from the
    CRM_INTERNAL_SERVICE_TOKEN environment variable in the X-Service-Token
    header (configured exclusively via environment variables, per the
    ticket's conventions). A missing/unset token yields 403 CRM_FORBIDDEN —
    fail-closed. S2-IAM will replace this shared-secret check with proper
    service-to-service authentication.
    """
    expected = os.environ.get("CRM_INTERNAL_SERVICE_TOKEN")
    if not expected or not x_service_token or x_service_token != expected:
        raise CRMError(
            status_code=403,
            code="CRM_FORBIDDEN",
            message="Internal endpoints accept service callers only.",
            details={"required_permission": PERM_WECHAT_BIND},
        )
    return Identity(
        org_id=x_org_id or DEFAULT_ORG_ID,
        site_id=x_site_id or DEFAULT_SITE_ID,
        user_id=SERVICE_CALLER_ID,
        permissions={PERM_WECHAT_BIND},
    )


def require_permission(identity: Identity, permission: str) -> None:
    if not identity.has(permission):
        raise CRMError(
            status_code=403,
            code="CRM_FORBIDDEN",
            message="Permission denied.",
            details={"required_permission": permission},
        )
