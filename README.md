# CRM Contact & WeChat Identity Binding API — delivery for ticket S2-CRM-010

Contact CRUD (single-item) plus two internal WeChat identity binding/unbinding
endpoints for a membership-space platform CRM. FastAPI + SQLAlchemy 2 +
Alembic + PostgreSQL 16. All data fictional; no real personal or enterprise
information; no client name anywhere.

## Endpoint table (the six ticketed routes)

| Method | Path | Purpose | Permission (stub) | Success | Typed failures |
|---|---|---|---|---|---|
| POST | `/api/crm/contacts` | Create a contact | `crm.contact.write` | 201 | 422 `CRM_VALIDATION_ERROR` |
| GET | `/api/crm/contacts/{id}` | Read one contact | `crm.contact.read` | 200 | 404 `CRM_CONTACT_NOT_FOUND` (cross-org or deleted) |
| PATCH | `/api/crm/contacts/{id}` | Update with optimistic lock (body carries `updated_at`) | `crm.contact.write` | 200 | 409 `CRM_CONFLICT` (stale `updated_at`, details carries server `current_updated_at`); 422 `CRM_IMMUTABLE_FIELD` (any `wechat_*` key); 404 |
| DELETE | `/api/crm/contacts/{id}` | Soft delete (`deleted_at` set) | `crm.contact.delete` | 204 | 404 (unknown / deleted / cross-org) |
| POST | `/api/crm/contacts/{id}/wechat-binding` | Bind unionid/openid (internal, service callers only) | `crm.contact.wechat_bind` + `X-Service-Token` | 200 | 403 `CRM_FORBIDDEN` (missing/wrong service token); 409 `CRM_WECHAT_ALREADY_BOUND` (unionid bound to another live contact in the same org — original untouched); 409 `CRM_CONFLICT` (contact already bound to a different unionid); 404; 422 |
| DELETE | `/api/crm/contacts/{id}/wechat-binding` | Unbind (status → `revoked`, unionid/openid cleared) | `crm.contact.wechat_bind` + `X-Service-Token` | 200 | 403 `CRM_FORBIDDEN`; 409 `CRM_CONFLICT` (not currently bound); 404 |

Error bodies always follow `{code, message, details}` (including FastAPI's own
422s, reshaped by the `RequestValidationError` handler into
`CRM_VALIDATION_ERROR`).

## Binding uniqueness & state model

- One live binding per `(org_id, wechat_unionid)` is enforced **in the
  database**: partial unique index
  `uq_crm_contacts_org_unionid_bound ON crm_contacts (org_id, wechat_unionid)
  WHERE wechat_bind_status = 'bound' AND deleted_at IS NULL`
  (migration `alembic/versions/0001_contacts_and_change_history.py`). A
  concurrent duplicate bind fails at the index; the service maps
  `IntegrityError` to `409 CRM_WECHAT_ALREADY_BOUND`.
- `unbind` is a state transition: `wechat_bind_status='bound' → 'revoked'`,
  `wechat_unionid` / `wechat_openid` / `wechat_bound_at` cleared. Revoked and
  soft-deleted rows leave the partial index, so the unionid can immediately be
  bound to another contact. Originals survive **only** in the change-history
  trail (`crm_contact_change_history`, columns `old_values` / `new_values`).
- `PATCH` can never touch `wechat_unionid` / `wechat_openid` /
  `wechat_bind_status`: carrying any of them returns
  `422 CRM_IMMUTABLE_FIELD` before any session work (enforced in both the
  schema validator and the service layer).
- Optimistic locking is atomic: PATCH executes
  `UPDATE ... WHERE id = :id AND updated_at = :token` inside PostgreSQL, so
  two concurrent PATCHes carrying the same token cannot both win (a
  check-then-act comparison in the application would allow a lost update).

## Binding sequence (where this ticket sits)

```
Mini program login ──► wx.login() code ──► IAM: code2Session exchange
   (out of scope here)                          │
                                                ▼ unionid + openid
              ┌─────────────────────────────────┘
              ▼
  POST /api/crm/contacts/{id}/wechat-binding      ← THIS TICKET (internal)
        caller: login/auth service (service caller identity),
        permission code crm.contact.wechat_bind
              │
              ▼
  crm_contacts: wechat_bind_status='bound', wechat_bound_at written,
  uniqueness checked against the partial unique index
```

The code2Session exchange (turning a wx login code into unionid/openid) is
owned by the IAM ticket; this API only **receives** the resulting
`unionid` / `openid`.

## IAM integration points (stubs to be replaced by S2-IAM)

> Security boundary note (anchored in the ticket's dependency clause — the
> ticket allows interface stubs while S2-IAM is not ready, and code2Session
> belongs to IAM): the shared-token check below is the documented stub.
> Transport security (HTTPS / TLS termination at the gateway) and full
> service-to-service authentication (request signature / nonce / mTLS) are
> deployment and IAM concerns that land with S2-IAM; this repo's job is the
> enforced, fail-closed token check plus the real permission-code gate.

| Stub (file) | Current stub behaviour | Swap point for S2-IAM |
|---|---|---|
| `crm/deps.py: get_identity` | Reads `X-Org-Id` / `X-Site-Id` / `X-User-Id` headers (fictional defaults when absent); grants the four ticket permission codes | Replace with the real IAM login-context dependency (org_id must come from the authenticated session) |
| `crm/deps.py: get_service_identity` | Enforces the "service callers only" rule with a real mechanism: `X-Service-Token` header must equal the `CRM_INTERNAL_SERVICE_TOKEN` environment variable, fail-closed (missing/unset → 403 `CRM_FORBIDDEN`); org context still from `X-Org-Id` | Replace the shared-secret check with service-to-service authentication from IAM |
| `crm/deps.py: require_permission` | Real check: raises 403 `CRM_FORBIDDEN` if the identity lacks the code | Code logic stays; the identity's permission set will come from IAM |

## Other integration points

- Database: `DATABASE_URL` environment variable (e.g.
  `postgresql+psycopg://postgres@127.0.0.1:5433/crm_2788`). No other config.
- Internal endpoints: `CRM_INTERNAL_SERVICE_TOKEN` environment variable —
  requests to the two binding endpoints must carry this value in the
  `X-Service-Token` header (fail-closed when unset).
- Redis (mentioned in the project's unified stack): not required by this
  ticket; nothing in these endpoints needs a cache. Listed here so the
  integration note is explicit.
- List/search endpoints for contacts: separate tickets — not implemented here.

## Running

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt   # Windows
# Linux/macOS: python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt

set DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5433/crm_2788    # Windows
# Linux/macOS: export DATABASE_URL=...

alembic upgrade head
uvicorn crm.app:app --port 8080
```

## Running the tests (PostgreSQL 16 required)

The suite creates a disposable database `crm_2788_test` on the PostgreSQL
server reachable at the host/port of `CRM_TEST_ADMIN_URL`
(default `postgresql+psycopg://postgres@127.0.0.1:5433/postgres`), runs
`alembic upgrade head` against it, and drops it afterwards. There is no
SQLite fallback — the binding-uniqueness behaviour under test is a real
PostgreSQL partial unique index.

```bash
python -m pytest tests -v --cov=crm --cov-report=term-missing
```

## Sample request/response pairs (curl)

```bash
# $BASE is wherever uvicorn serves, e.g. BASE=http://api.example.com:8080
# 1. create
curl -s -X POST $BASE/api/crm/contacts -H "Content-Type: application/json" \
  -d '{"company_id":"00000000-0000-4000-8000-000000000010","name":"Zhang San (fictional)"}'
# -> 201 {"id":"...","name":"Zhang San (fictional)","wechat_bind_status":"unbound",...}

# 2. patch with a stale updated_at -> optimistic lock
curl -s -X PATCH $BASE/api/crm/contacts/<id> -H "Content-Type: application/json" \
  -d '{"title":"New Title","updated_at":"2000-01-01T00:00:00+00:00"}'
# -> 409 {"code":"CRM_CONFLICT","message":"...","details":{"current_updated_at":"..."}}

# 3. bind (internal endpoint; service token required)
curl -s -X POST $BASE/api/crm/contacts/<id>/wechat-binding \
  -H "Content-Type: application/json" -H "X-Service-Token: $SERVICE_TOKEN" \
  -d '{"unionid":"unionid-demo-1","openid":"openid-demo-1"}'
# -> 200 {"wechat_bind_status":"bound","wechat_bound_at":"...",...}

# 4. duplicate bind on a second contact -> 409, first binding untouched
# -> 409 {"code":"CRM_WECHAT_ALREADY_BOUND","details":{"bound_contact_id":"..."}}

# 5. unbind (service token required)
curl -s -X DELETE $BASE/api/crm/contacts/<id>/wechat-binding -H "X-Service-Token: $SERVICE_TOKEN"
# -> 200 {"wechat_bind_status":"revoked","wechat_unionid":null,"wechat_openid":null,...}

# 6. the freed unionid re-binds to another contact -> 200
```

## Scope boundaries (per the ticket)

Covered: the 4 CRUD endpoints + 2 internal binding endpoints, service layer
(`crm/services/contact_service.py`), Pydantic schemas, Alembic migration,
pytest + httpx test suite with coverage, this README.
Excluded: contact list/search endpoints (separate tickets), the WeChat
code2Session exchange (IAM), the IAM implementation itself (stubbed above).

## Delivery & verification guide

- Verification log with real command outputs: see `verification_log.md` and
  the per-gate records in `evidence/`.
- Test-to-AC mapping: every acceptance criterion is asserted in
  `tests/test_contacts_crud.py` and `tests/test_wechat_binding.py`
  (see the mapping table in the delivery note).
