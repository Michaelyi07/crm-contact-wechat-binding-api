"""Contact endpoints (the six ticketed routes) + the shared router wiring."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_session
from ..deps import (PERM_CONTACT_DELETE, PERM_CONTACT_READ, PERM_CONTACT_WRITE,
                    PERM_WECHAT_BIND, Identity, get_identity,
                    get_service_identity, require_permission)
from ..schemas import ContactCreate, ContactOut, ContactPatch, \
    WechatBindingCreate
from ..services import contact_service

router = APIRouter(prefix="/api/crm/contacts", tags=["crm-contacts"])

# Internal binding endpoints: service callers only (login / mini-program
# auth flow), permission code crm.contact.wechat_bind. This ticket receives
# the unionid/openid produced by IAM's code2Session exchange — the exchange
# itself is out of scope here.
internal_router = APIRouter(prefix="/api/crm/contacts",
                            tags=["crm-contacts-internal"])


@router.post("", response_model=ContactOut, status_code=201)
def create_contact(payload: ContactCreate,
                   identity: Identity = Depends(get_identity),
                   session: Session = Depends(get_session)) -> ContactOut:
    require_permission(identity, PERM_CONTACT_WRITE)
    contact = contact_service.create_contact(session, identity,
                                             payload.model_dump())
    return ContactOut.model_validate(contact)


@router.get("/{contact_id}", response_model=ContactOut)
def get_contact(contact_id: uuid.UUID,
                identity: Identity = Depends(get_identity),
                session: Session = Depends(get_session)) -> ContactOut:
    require_permission(identity, PERM_CONTACT_READ)
    contact = contact_service.get_contact(session, identity, contact_id)
    return ContactOut.model_validate(contact)


@router.patch("/{contact_id}", response_model=ContactOut)
def patch_contact(contact_id: uuid.UUID, payload: ContactPatch,
                  identity: Identity = Depends(get_identity),
                  session: Session = Depends(get_session)) -> ContactOut:
    require_permission(identity, PERM_CONTACT_WRITE)
    contact = contact_service.patch_contact(session, identity, contact_id,
                                            payload.model_dump(
                                                exclude_unset=True))
    return ContactOut.model_validate(contact)


@router.delete("/{contact_id}", status_code=204)
def delete_contact(contact_id: uuid.UUID,
                   identity: Identity = Depends(get_identity),
                   session: Session = Depends(get_session)) -> None:
    require_permission(identity, PERM_CONTACT_DELETE)
    contact_service.soft_delete_contact(session, identity, contact_id)


@internal_router.post("/{contact_id}/wechat-binding",
                      response_model=ContactOut)
def bind_wechat(contact_id: uuid.UUID, payload: WechatBindingCreate,
                identity: Identity = Depends(get_service_identity),
                session: Session = Depends(get_session)) -> ContactOut:
    require_permission(identity, PERM_WECHAT_BIND)
    contact = contact_service.bind_wechat(session, identity, contact_id,
                                          payload.unionid, payload.openid)
    return ContactOut.model_validate(contact)


@internal_router.delete("/{contact_id}/wechat-binding",
                        response_model=ContactOut)
def unbind_wechat(contact_id: uuid.UUID,
                  identity: Identity = Depends(get_service_identity),
                  session: Session = Depends(get_session)) -> ContactOut:
    require_permission(identity, PERM_WECHAT_BIND)
    contact = contact_service.unbind_wechat(session, identity, contact_id)
    return ContactOut.model_validate(contact)
