"""AC1 (CRUD half): POST / GET / PATCH / DELETE contacts — success and
failure cases for every endpoint, against real PostgreSQL 16 via httpx."""
from __future__ import annotations

from datetime import datetime, timedelta

from tests.conftest import HEADERS, OTHER_ORG, OTHER_ORG_HEADERS, \
    create_contact, make_contact_payload


# ---------- POST /api/crm/contacts ----------

def test_post_contact_success(client):
    body = create_contact(client)
    assert body["name"] == "Zhang San (fictional)"
    assert body["wechat_bind_status"] == "unbound"
    assert body["wechat_unionid"] is None
    assert body["org_id"] == HEADERS["X-Org-Id"]
    assert body["deleted_at"] is None


def test_post_contact_failure_missing_name(client):
    resp = client.post("/api/crm/contacts",
                       json=make_contact_payload(name=None), headers=HEADERS)
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "CRM_VALIDATION_ERROR"
    assert {"code", "message", "details"} <= set(body)


def test_post_contact_failure_invalid_uuid(client):
    resp = client.post("/api/crm/contacts",
                       json=make_contact_payload(company_id="not-a-uuid"),
                       headers=HEADERS)
    assert resp.status_code == 422


# ---------- GET /api/crm/contacts/{id} ----------

def test_get_contact_success(client):
    created = create_contact(client)
    resp = client.get(f"/api/crm/contacts/{created['id']}", headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json()["id"] == created["id"]


def test_get_contact_cross_org_returns_404_crm_contact_not_found(client):
    created = create_contact(client)
    resp = client.get(f"/api/crm/contacts/{created['id']}",
                      headers=OTHER_ORG_HEADERS)
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "CRM_CONTACT_NOT_FOUND"


def test_get_contact_after_soft_delete_returns_404(client):
    created = create_contact(client)
    resp = client.delete(f"/api/crm/contacts/{created['id']}", headers=HEADERS)
    assert resp.status_code == 204
    resp = client.get(f"/api/crm/contacts/{created['id']}", headers=HEADERS)
    assert resp.status_code == 404
    assert resp.json()["code"] == "CRM_CONTACT_NOT_FOUND"


def test_get_contact_unknown_id_404(client):
    resp = client.get(
        "/api/crm/contacts/00000000-0000-4000-8000-ffffffffffff",
        headers=HEADERS)
    assert resp.status_code == 404
    assert resp.json()["code"] == "CRM_CONTACT_NOT_FOUND"


# ---------- PATCH /api/crm/contacts/{id} ----------

def test_patch_contact_success(client):
    created = create_contact(client)
    resp = client.patch(f"/api/crm/contacts/{created['id']}",
                        json={"title": "Ops Director",
                              "updated_at": created["updated_at"]},
                        headers=HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["title"] == "Ops Director"
    assert body["name"] == created["name"]


def test_patch_optimistic_lock_stale_updated_at_409_crm_conflict(client):
    created = create_contact(client)
    stale = (datetime.fromisoformat(created["updated_at"])
             - timedelta(seconds=1)).isoformat()
    resp = client.patch(f"/api/crm/contacts/{created['id']}",
                        json={"title": "Should Lose", "updated_at": stale},
                        headers=HEADERS)
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "CRM_CONFLICT"
    assert "current_updated_at" in body["details"]
    # The current server value is returned so the client can retry cleanly.
    assert body["details"]["current_updated_at"] == created["updated_at"]
    # Title unchanged.
    resp = client.get(f"/api/crm/contacts/{created['id']}", headers=HEADERS)
    assert resp.json()["title"] == created["title"]


def test_patch_optimistic_lock_two_stale_writers_only_first_wins(client):
    created = create_contact(client)
    token = created["updated_at"]
    first = client.patch(f"/api/crm/contacts/{created['id']}",
                         json={"title": "Winner", "updated_at": token},
                         headers=HEADERS)
    assert first.status_code == 200
    second = client.patch(f"/api/crm/contacts/{created['id']}",
                          json={"title": "Loser", "updated_at": token},
                          headers=HEADERS)
    assert second.status_code == 409
    assert second.json()["code"] == "CRM_CONFLICT"
    resp = client.get(f"/api/crm/contacts/{created['id']}", headers=HEADERS)
    assert resp.json()["title"] == "Winner"


def test_patch_missing_updated_at_422(client):
    created = create_contact(client)
    resp = client.patch(f"/api/crm/contacts/{created['id']}",
                        json={"title": "No Token"}, headers=HEADERS)
    assert resp.status_code == 422


def test_patch_wechat_unionid_422_crm_immutable_field(client):
    """AC4: PATCH with `wechat_unionid` returns 422."""
    created = create_contact(client)
    resp = client.patch(f"/api/crm/contacts/{created['id']}",
                        json={"wechat_unionid": "u-attacker",
                              "updated_at": created["updated_at"]},
                        headers=HEADERS)
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "CRM_IMMUTABLE_FIELD"
    assert body["details"]["fields"] == ["wechat_unionid"]


def test_patch_wechat_openid_and_bind_status_422_individually_and_combined(client):
    created = create_contact(client)
    for carried in ({"wechat_openid": "o-attacker"},
                    {"wechat_bind_status": "bound"},
                    {"wechat_unionid": "u-attacker", "wechat_openid": "o-x",
                     "wechat_bind_status": "bound"}):
        resp = client.patch(f"/api/crm/contacts/{created['id']}",
                            json={**carried,
                                  "updated_at": created["updated_at"]},
                            headers=HEADERS)
        assert resp.status_code == 422, carried
        assert resp.json()["code"] == "CRM_IMMUTABLE_FIELD"
    # The immutable guard fires before any session work: nothing was written.
    resp = client.get(f"/api/crm/contacts/{created['id']}", headers=HEADERS)
    assert resp.json()["wechat_bind_status"] == "unbound"


def test_patch_cross_org_404(client):
    created = create_contact(client)
    resp = client.patch(f"/api/crm/contacts/{created['id']}",
                        json={"title": "X", "updated_at":
                              created["updated_at"]},
                        headers=OTHER_ORG_HEADERS)
    assert resp.status_code == 404
    assert resp.json()["code"] == "CRM_CONTACT_NOT_FOUND"


# ---------- DELETE /api/crm/contacts/{id} (soft) ----------

def test_delete_soft_and_row_invisible_afterwards(client):
    created = create_contact(client)
    resp = client.delete(f"/api/crm/contacts/{created['id']}", headers=HEADERS)
    assert resp.status_code == 204
    # Soft delete: GET and a repeated DELETE both yield the same 404 code as
    # cross-org access (existence never leaks).
    assert client.get(f"/api/crm/contacts/{created['id']}",
                      headers=HEADERS).status_code == 404
    resp = client.delete(f"/api/crm/contacts/{created['id']}", headers=HEADERS)
    assert resp.status_code == 404
    assert resp.json()["code"] == "CRM_CONTACT_NOT_FOUND"


def test_delete_failure_unknown_id_404(client):
    resp = client.delete(
        "/api/crm/contacts/00000000-0000-4000-8000-ffffffffffff",
        headers=HEADERS)
    assert resp.status_code == 404
    assert resp.json()["code"] == "CRM_CONTACT_NOT_FOUND"


def test_soft_deleted_row_still_in_database(client, engine):
    """Soft delete sets deleted_at; the row itself remains in PostgreSQL."""
    from sqlalchemy import text

    created = create_contact(client)
    client.delete(f"/api/crm/contacts/{created['id']}", headers=HEADERS)
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT deleted_at IS NOT NULL FROM crm_contacts WHERE id = :id"),
            {"id": created["id"]}).scalar()
    assert row is True


# ---------- permission stub guard ----------

def test_error_body_shape_is_code_message_details(client):
    resp = client.get(
        "/api/crm/contacts/00000000-0000-4000-8000-ffffffffffff",
        headers=HEADERS)
    body = resp.json()
    assert set(body) == {"code", "message", "details"}


def test_change_history_records_create_and_delete(client, engine):
    from sqlalchemy import text

    created = create_contact(client)
    client.delete(f"/api/crm/contacts/{created['id']}", headers=HEADERS)
    with engine.connect() as conn:
        types = [r[0] for r in conn.execute(text(
            "SELECT change_type FROM crm_contact_change_history "
            "ORDER BY created_at"))]
    assert types == ["create", "delete"]


# ---------- null semantics on PATCH (absent vs null) ----------

def test_patch_null_clears_nullable_field(client):
    created = create_contact(client)
    resp = client.patch(f"/api/crm/contacts/{created['id']}",
                        json={"title": None, "updated_at":
                              created["updated_at"]},
                        headers=HEADERS)
    assert resp.status_code == 200
    body = resp.json()
    assert body["title"] is None


def test_patch_null_on_non_nullable_field_422(client):
    created = create_contact(client)
    resp = client.patch(f"/api/crm/contacts/{created['id']}",
                        json={"name": None, "updated_at":
                              created["updated_at"]},
                        headers=HEADERS)
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "CRM_VALIDATION_ERROR"
    assert body["details"]["fields"] == ["name"]


# ---------- route-level errors use the unified envelope ----------

def test_unknown_route_404_uses_unified_error_body(client):
    resp = client.get("/api/nonexistent", headers=HEADERS)
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "CRM_ROUTE_NOT_FOUND"
    assert set(body) == {"code", "message", "details"}


def test_wrong_method_405_uses_unified_error_body(client):
    resp = client.put(f"/api/crm/contacts/"
                      "00000000-0000-4000-8000-000000000010",
                      json={}, headers=HEADERS)
    assert resp.status_code == 405
    body = resp.json()
    assert body["code"] == "CRM_METHOD_NOT_ALLOWED"


# ---------- input format validation ----------

def test_create_invalid_mobile_422(client):
    resp = client.post("/api/crm/contacts",
                       json=make_contact_payload(mobile="not-a-phone!"),
                       headers=HEADERS)
    assert resp.status_code == 422
    assert resp.json()["code"] == "CRM_VALIDATION_ERROR"


def test_create_invalid_email_422(client):
    resp = client.post("/api/crm/contacts",
                       json=make_contact_payload(email="not-an-email"),
                       headers=HEADERS)
    assert resp.status_code == 422
    assert resp.json()["code"] == "CRM_VALIDATION_ERROR"


def test_patch_invalid_mobile_422(client):
    created = create_contact(client)
    resp = client.patch(f"/api/crm/contacts/{created['id']}",
                        json={"mobile": "bad mobile @@@", "updated_at":
                              created["updated_at"]},
                        headers=HEADERS)
    assert resp.status_code == 422
    assert resp.json()["code"] == "CRM_VALIDATION_ERROR"
