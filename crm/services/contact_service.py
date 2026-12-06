"""Contact business logic. All endpoint behaviour lives here per the ticket:
"逻辑放 crm/services/contact_service.py"."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..deps import Identity
from ..errors import CRMError
from ..models import (BIND_STATUS_BOUND, BIND_STATUS_REVOKED,
                      BIND_STATUS_UNBOUND, BINDABLE_FIELDS,
                      NON_NULLABLE_FIELDS, WECHAT_IMMUTABLE_FIELDS, Contact,
                      ContactChangeHistory)


def _get_live_contact(session: Session, org_id: uuid.UUID,
                      contact_id: uuid.UUID) -> Contact:
    """Fetch the contact scoped to the caller's org; deleted rows and rows
    belonging to other orgs both return 404 CRM_CONTACT_NOT_FOUND (existence
    never leaks across orgs)."""
    contact = session.get(Contact, contact_id)
    if (contact is None or contact.deleted_at is not None
            or contact.org_id != org_id):
        raise CRMError(
            status_code=404,
            code="CRM_CONTACT_NOT_FOUND",
            message="Contact not found.",
            details={"contact_id": str(contact_id)},
        )
    return contact


def _record_change(session: Session, identity: Identity, contact: Contact,
                   change_type: str, old_values: dict | None,
                   new_values: dict | None,
                   note: str | None = None) -> None:
    session.add(ContactChangeHistory(
        contact_id=contact.id,
        org_id=contact.org_id,
        site_id=contact.site_id,
        created_by=identity.user_id,
        change_type=change_type,
        old_values=old_values,
        new_values=new_values,
        note=note,
    ))


def create_contact(session: Session, identity: Identity, payload: dict) -> Contact:
    contact = Contact(
        org_id=identity.org_id,
        site_id=identity.site_id,
        created_by=identity.user_id,
        wechat_bind_status=BIND_STATUS_UNBOUND,
        **{f: payload[f] for f in BINDABLE_FIELDS if payload.get(f) is not None},
    )
    session.add(contact)
    session.flush()
    _record_change(session, identity, contact, "create", None,
                   {"name": contact.name})
    return contact


def get_contact(session: Session, identity: Identity,
                contact_id: uuid.UUID) -> Contact:
    return _get_live_contact(session, identity.org_id, contact_id)


def patch_contact(session: Session, identity: Identity, contact_id: uuid.UUID,
                  payload: dict) -> Contact:
    contact = _get_live_contact(session, identity.org_id, contact_id)

    carried = [f for f in WECHAT_IMMUTABLE_FIELDS if f in payload]
    if carried:
        raise CRMError(
            status_code=422,
            code="CRM_IMMUTABLE_FIELD",
            message="WeChat identity fields cannot be modified via PATCH.",
            details={"fields": carried},
        )

    # Optimistic locking: the client must echo the updated_at it read.
    client_updated_at = payload.get("updated_at")
    if not isinstance(client_updated_at, datetime):
        raise CRMError(
            status_code=422,
            code="CRM_VALIDATION_ERROR",
            message="updated_at is required for PATCH (optimistic lock).",
        )

    # Writable fields only. `exclude_unset` upstream distinguishes "field
    # absent" from "field = null": null clears a nullable field, null for a
    # non-nullable field is rejected.
    changes = {}
    for f in BINDABLE_FIELDS:
        if f not in payload:
            continue
        new = payload[f]
        if new is None:
            if f in NON_NULLABLE_FIELDS:
                raise CRMError(
                    status_code=422,
                    code="CRM_VALIDATION_ERROR",
                    message=f"{f} cannot be null.",
                    details={"fields": [f]},
                )
        old = getattr(contact, f)
        if old != new:
            changes[f] = (old, new)
    if not changes:
        return contact

    # Optimistic lock as an ATOMIC conditional UPDATE: the WHERE clause
    # re-checks updated_at inside PostgreSQL, so two concurrent PATCHes
    # carrying the same token cannot both win (a check-then-act comparison
    # in Python would allow a lost update between compare and flush).
    from sqlalchemy import update

    stmt = (update(Contact)
            .where(Contact.id == contact.id,
                   Contact.updated_at == client_updated_at)
            .values(**{f: new for f, (_old, new) in changes.items()}))
    result = session.execute(stmt)
    if result.rowcount == 0:
        # Stale token: report the server's current value so the client can
        # retry with a fresh read.
        session.rollback()
        current = _get_live_contact(session, identity.org_id, contact_id)
        raise CRMError(
            status_code=409,
            code="CRM_CONFLICT",
            message="Contact was modified by someone else; refresh and retry.",
            details={"current_updated_at": current.updated_at.isoformat()},
        )
    session.expire(contact)
    session.refresh(contact)
    _record_change(session, identity, contact, "update", None,
                   {f: {"old": old, "new": new}
                    for f, (old, new) in changes.items()})
    return contact


def soft_delete_contact(session: Session, identity: Identity,
                        contact_id: uuid.UUID) -> None:
    contact = _get_live_contact(session, identity.org_id, contact_id)
    from ..models import utcnow
    contact.deleted_at = utcnow()
    # A soft-deleted row leaves the partial unique index, so its unionid (if
    # any) can be bound to another contact. Status columns are left as-is.
    _record_change(session, identity, contact, "delete", None,
                   {"name": contact.name})


def bind_wechat(session: Session, identity: Identity, contact_id: uuid.UUID,
                unionid: str, openid: str) -> Contact:
    """Internal endpoint logic (service callers only, crm.contact.wechat_bind).

    - success: wechat_bind_status=bound, wechat_bound_at written
    - the unionid already bound to ANOTHER live contact in the same org:
      409 CRM_WECHAT_ALREADY_BOUND, the original binding untouched
      (database-enforced by the partial unique index; IntegrityError maps to
      the typed error)
    - re-binding the SAME contact with the same unionid is idempotent
    - this contact already bound to a DIFFERENT unionid: 409 CRM_CONFLICT
    - code2Session exchange stays with IAM: this function only receives the
      resulting unionid/openid.
    """
    contact = _get_live_contact(session, identity.org_id, contact_id)

    if (contact.wechat_bind_status == BIND_STATUS_BOUND
            and contact.wechat_unionid != unionid):
        raise CRMError(
            status_code=409,
            code="CRM_CONFLICT",
            message="Contact is already bound to a different WeChat identity.",
            details={"current_unionid": contact.wechat_unionid},
        )
    if (contact.wechat_bind_status == BIND_STATUS_BOUND
            and contact.wechat_unionid == unionid):
        return contact  # idempotent re-bind of the same identity

    holder = session.execute(
        select(Contact).where(
            Contact.org_id == identity.org_id,
            Contact.wechat_unionid == unionid,
            Contact.wechat_bind_status == BIND_STATUS_BOUND,
            Contact.deleted_at.is_(None),
            Contact.id != contact.id,
        )
    ).scalar_one_or_none()
    if holder is not None:
        raise CRMError(
            status_code=409,
            code="CRM_WECHAT_ALREADY_BOUND",
            message="This unionid is already bound to another contact.",
            details={"bound_contact_id": str(holder.id)},
        )

    old_values = {
        "wechat_unionid": contact.wechat_unionid,
        "wechat_openid": contact.wechat_openid,
        "wechat_bind_status": contact.wechat_bind_status,
    }
    contact.wechat_unionid = unionid
    contact.wechat_openid = openid
    contact.wechat_bind_status = BIND_STATUS_BOUND
    from ..models import utcnow
    contact.wechat_bound_at = utcnow()

    try:
        session.flush()
    except IntegrityError:
        # Concurrent bind raced past the SELECT: the partial unique index
        # (org_id, wechat_unionid) WHERE bound AND not deleted rejects it.
        session.rollback()
        raise CRMError(
            status_code=409,
            code="CRM_WECHAT_ALREADY_BOUND",
            message="This unionid is already bound to another contact.",
            details={"contact_id": str(contact_id)},
        )
    _record_change(session, identity, contact, "wechat_bind", old_values,
                   {"wechat_unionid": unionid, "wechat_openid": openid})
    return contact


def unbind_wechat(session: Session, identity: Identity,
                  contact_id: uuid.UUID) -> Contact:
    """Internal endpoint logic. Unbind is a state transition:
    - wechat_bind_status=revoked, wechat_unionid / wechat_openid cleared
      (originals survive only in the change-history trail)
    - revoking an already-revoked / never-bound contact returns 409, never a
      silent second revoke
    - the freed unionid can immediately be bound to another contact.
    """
    contact = _get_live_contact(session, identity.org_id, contact_id)
    if contact.wechat_bind_status != BIND_STATUS_BOUND:
        raise CRMError(
            status_code=409,
            code="CRM_CONFLICT",
            message="Contact is not currently bound to a WeChat identity.",
            details={"current_bind_status": contact.wechat_bind_status},
        )

    old_values = {
        "wechat_unionid": contact.wechat_unionid,
        "wechat_openid": contact.wechat_openid,
        "wechat_bind_status": contact.wechat_bind_status,
    }
    contact.wechat_bind_status = BIND_STATUS_REVOKED
    contact.wechat_unionid = None
    contact.wechat_openid = None
    contact.wechat_bound_at = None
    _record_change(session, identity, contact, "wechat_unbind", old_values,
                   None)
    return contact
