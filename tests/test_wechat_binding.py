"""AC1 (binding half), AC2, AC3: the two internal binding endpoints —
success and failure cases, tested through httpx against real PostgreSQL 16."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import text

from tests.conftest import (BAD_TOKEN_HEADERS, HEADERS, SERVICE_HEADERS,
                            SERVICE_TOKEN, bind, create_contact)


# ---------- AC2: duplicate unionid bind -> 409, first binding untouched ----------

def test_duplicate_bind_409_and_first_binding_unchanged(client):
    first = create_contact(client)
    second = create_contact(client)

    bind_resp = bind(client, first["id"], "unionid-dup-1")
    assert bind_resp.status_code == 200
    bound_body = bind_resp.json()
    assert bound_body["wechat_bind_status"] == "bound"
    assert bound_body["wechat_bound_at"] is not None

    resp = bind(client, second["id"], "unionid-dup-1")
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "CRM_WECHAT_ALREADY_BOUND"
    assert body["details"]["bound_contact_id"] == first["id"]

    # First binding remains unchanged: re-read contact #1 and compare field
    # by field against what the successful bind returned. Timestamps are
    # compared as instants (both responses render the same UTC moment).
    re_read = client.get(f"/api/crm/contacts/{first['id']}",
                         headers=SERVICE_HEADERS).json()
    assert re_read["wechat_bind_status"] == "bound"
    assert re_read["wechat_unionid"] == "unionid-dup-1"
    assert re_read["wechat_openid"] == "o-x-1"
    assert (datetime.fromisoformat(re_read["wechat_bound_at"])
            == datetime.fromisoformat(bound_body["wechat_bound_at"]))
    assert (datetime.fromisoformat(re_read["updated_at"])
            == datetime.fromisoformat(bound_body["updated_at"]))


# ---------- AC3: unbind -> revoked, cleared, unionid re-bindable ----------

def test_unbind_revokes_clears_and_unionid_rebindable(client):
    first = create_contact(client)
    second = create_contact(client)
    assert bind(client, first["id"], "unionid-rebind-1").status_code == 200

    resp = client.delete(f"/api/crm/contacts/{first['id']}/wechat-binding",
                         headers=SERVICE_HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["wechat_bind_status"] == "revoked"
    assert body["wechat_unionid"] is None
    assert body["wechat_openid"] is None
    assert body["wechat_bound_at"] is None

    # The freed unionid binds to another contact.
    resp = bind(client, second["id"], "unionid-rebind-1")
    assert resp.status_code == 200
    assert resp.json()["wechat_bind_status"] == "bound"


def test_unbind_originals_survive_only_in_change_history(client, engine):
    first = create_contact(client)
    assert bind(client, first["id"], "unionid-history-1",
                openid="openid-history-1").status_code == 200
    assert client.delete(
        f"/api/crm/contacts/{first['id']}/wechat-binding",
        headers=SERVICE_HEADERS).status_code == 200

    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT old_values FROM crm_contact_change_history "
            "WHERE change_type = 'wechat_unbind' "
            "ORDER BY created_at DESC LIMIT 1")).fetchall()
    assert rows, "unbind must be recorded in the change history"
    old = rows[0][0]
    assert old["wechat_unionid"] == "unionid-history-1"
    assert old["wechat_openid"] == "openid-history-1"
    assert old["wechat_bind_status"] == "bound"


def test_unbind_already_revoked_409(client):
    first = create_contact(client)
    assert bind(client, first["id"], "unionid-twice-1").status_code == 200
    assert client.delete(f"/api/crm/contacts/{first['id']}/wechat-binding",
                         headers=SERVICE_HEADERS).status_code == 200
    resp = client.delete(f"/api/crm/contacts/{first['id']}/wechat-binding",
                         headers=SERVICE_HEADERS)
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "CRM_CONFLICT"
    assert body["details"]["current_bind_status"] == "revoked"


def test_unbind_never_bound_409(client):
    first = create_contact(client)
    resp = client.delete(f"/api/crm/contacts/{first['id']}/wechat-binding",
                         headers=SERVICE_HEADERS)
    assert resp.status_code == 409
    assert resp.json()["code"] == "CRM_CONFLICT"
    assert resp.json()["details"]["current_bind_status"] == "unbound"


# ---------- binding failure cases beyond AC2 ----------

def test_bind_cross_org_contact_404(client):
    first = create_contact(client)
    resp = bind(client, first["id"], "unionid-cross-1")
    assert resp.status_code == 200
    resp = bind(client, first["id"], "unionid-cross-1",
                headers={"X-Org-Id": "00000000-0000-4000-8000-0000000000aa", "X-Service-Token": SERVICE_TOKEN})
    assert resp.status_code == 404
    assert resp.json()["code"] == "CRM_CONTACT_NOT_FOUND"


def test_bind_unknown_contact_404(client):
    resp = bind(client, "00000000-0000-4000-8000-ffffffffffff",
                "unionid-u-1")
    assert resp.status_code == 404
    assert resp.json()["code"] == "CRM_CONTACT_NOT_FOUND"


def test_bind_contact_already_bound_to_different_unionid_409(client):
    first = create_contact(client)
    assert bind(client, first["id"], "unionid-a-1").status_code == 200
    resp = bind(client, first["id"], "unionid-a-2")
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "CRM_CONFLICT"
    assert body["details"]["current_unionid"] == "unionid-a-1"


def test_bind_same_contact_same_unionid_idempotent(client):
    first = create_contact(client)
    assert bind(client, first["id"], "unionid-idem-1").status_code == 200
    resp = bind(client, first["id"], "unionid-idem-1", openid="o-x-1b")
    assert resp.status_code == 200
    body = resp.json()
    assert body["wechat_bind_status"] == "bound"
    assert body["wechat_openid"] == "o-x-1"


def test_bind_missing_unionid_422(client):
    first = create_contact(client)
    resp = client.post(f"/api/crm/contacts/{first['id']}/wechat-binding",
                       json={"openid": "o-x-1"}, headers=SERVICE_HEADERS)
    assert resp.status_code == 422
    assert resp.json()["code"] == "CRM_VALIDATION_ERROR"


def test_bind_missing_openid_422(client):
    first = create_contact(client)
    resp = client.post(f"/api/crm/contacts/{first['id']}/wechat-binding",
                       json={"unionid": "unionid-o-1"}, headers=SERVICE_HEADERS)
    assert resp.status_code == 422


def test_bind_after_soft_delete_frees_unionid(client):
    first = create_contact(client)
    second = create_contact(client)
    assert bind(client, first["id"], "unionid-softdel-1").status_code == 200
    assert client.delete(f"/api/crm/contacts/{first['id']}",
                         headers=SERVICE_HEADERS).status_code == 204
    # The soft-deleted holder leaves the partial unique index; the unionid
    # binds to a live contact.
    resp = bind(client, second["id"], "unionid-softdel-1")
    assert resp.status_code == 200
    assert resp.json()["wechat_bind_status"] == "bound"


def test_bind_recorded_in_change_history(client, engine):
    first = create_contact(client)
    assert bind(client, first["id"], "unionid-hist-1").status_code == 200
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT change_type, new_values FROM crm_contact_change_history "
            "WHERE change_type = 'wechat_bind' ORDER BY created_at")).fetchall()
    assert rows and rows[0][1]["wechat_unionid"] == "unionid-hist-1"


# ---------- "service callers only": real code-level enforcement ----------

def test_bind_without_service_token_403(client):
    first = create_contact(client)
    resp = client.post(f"/api/crm/contacts/{first['id']}/wechat-binding",
                       json={"unionid": "unionid-notok-1", "openid": "o-x"},
                       headers=HEADERS)
    assert resp.status_code == 403
    body = resp.json()
    assert body["code"] == "CRM_FORBIDDEN"
    assert body["details"]["required_permission"] == "crm.contact.wechat_bind"


def test_bind_with_wrong_service_token_403(client):
    first = create_contact(client)
    resp = bind(client, first["id"], "unionid-badtok-1",
                headers=BAD_TOKEN_HEADERS)
    assert resp.status_code == 403
    assert resp.json()["code"] == "CRM_FORBIDDEN"


def test_unbind_without_service_token_403(client):
    first = create_contact(client)
    resp = client.delete(f"/api/crm/contacts/{first['id']}/wechat-binding",
                         headers=HEADERS)
    assert resp.status_code == 403
    assert resp.json()["code"] == "CRM_FORBIDDEN"


def test_concurrent_bind_race_maps_integrity_error_to_409(client, monkeypatch):
    """The partial unique index is the last line of defence: when a
    concurrent bind slips past the SELECT check, the flush hits the index
    and the IntegrityError must surface as 409 CRM_WECHAT_ALREADY_BOUND
    (not a 500). The SELECT is forced to miss here to simulate the race
    window."""
    import sqlalchemy

    import crm.services.contact_service as cs
    from crm.models import Contact

    first = create_contact(client)
    second = create_contact(client)
    assert bind(client, first["id"], "unionid-race-1").status_code == 200

    real_select = cs.select

    def blind_select(*args, **kwargs):
        # The racing request's SELECT misses the holder (row not visible).
        return real_select(Contact).where(sqlalchemy.text("false"))

    monkeypatch.setattr(cs, "select", blind_select)
    resp = bind(client, second["id"], "unionid-race-1")
    monkeypatch.undo()
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "CRM_WECHAT_ALREADY_BOUND"
    # details carries `contact_id` (the racer) rather than `bound_contact_id`
    # (the holder) — proving this 409 came from the IntegrityError/index path,
    # not from the holder SELECT.
    assert body["details"].get("contact_id") == second["id"]
    assert "bound_contact_id" not in body["details"]
    # The original binding survived the failed race.
    re_read = client.get(f"/api/crm/contacts/{first['id']}",
                         headers=HEADERS).json()
    assert re_read["wechat_bind_status"] == "bound"
