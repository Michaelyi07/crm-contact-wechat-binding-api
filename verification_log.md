# Verification Log — Contact CRUD API and WeChat Identity Binding/Unbinding Internal API

All commands below were really run on 2026-12-06; raw outputs are attached in
`evidence/` and quoted here. No "expected output" anywhere — every block is a
captured transcript.

## Environment

| Component | Version / value |
|---|---|
| OS | Windows 10 (win32) |
| Python | 3.13.14 (dedicated venv `D:\tmp\delivery-venvs\2788`) |
| FastAPI | 0.165.2 |
| SQLAlchemy | 2.1.10 |
| Alembic | 1.20.1 |
| psycopg (PostgreSQL driver) | 3.x (`psycopg[binary]`) |
| pytest / pytest-cov | 9.2.0 / 7.1.0 |
| PostgreSQL | 16.9 (`postgres (PostgreSQL) 16.9`), server at `127.0.0.1:5433` |
| Test database | disposable database `crm_2788_test`, created and migrated per test session by `tests/conftest.py` (no SQLite anywhere) |
| App database for the curl smoke | `crm_2788` on the same PostgreSQL 16.9 server; `CRM_INTERNAL_SERVICE_TOKEN` set from the environment |

## 1. Full test suite with coverage (AC1: coverage >= 80%)

Command:

```bash
python -m pytest tests -v --cov=crm --cov-report=term-missing
```

Environment: Python 3.13.14 venv, disposable PostgreSQL 16.9 database
`crm_2788_test` created by the session fixture, migrations applied with
`alembic upgrade head` by the same fixture. Full raw output:
`evidence/pytest_final_output.txt`. Summary (tail):

```
Name                                    Stmts   Miss  Cover   Missing
------------------------------------------------------------------------
crm\api\contacts.py                      39      0   100%
crm\app.py                               15      0   100%
crm\db.py                                16      0   100%
crm\deps.py                              33      1    97%   104
crm\errors.py                            23      0   100%
crm\models.py                            45      0   100%
crm\schemas.py                           51      0   100%
crm\services\contact_service.py          94      3    97%   79, 89, 115
------------------------------------------------------------------------
TOTAL                                   316      4    99%
============================= 43 passed in 25.11s =============================
```

43 passed, total coverage 99% (>= 80%).

## 2. Per-AC gates (`verify_gates.py`)

Command: `python verify_gates.py` (runs focused pytest subsets per
acceptance criterion). Raw output: `evidence/gates_output.txt`.

```
[PASS] AC1a six endpoints, success and failure test cases each
       40 passed in 19.71s
[PASS] AC2 same unionid to a second contact returns 409, first binding unchanged (test assertion)
       1 passed in 7.60s
[PASS] AC3 after unbinding wechat_bind_status=revoked and unionid cleared, same unionid re-bindable (test assertion)
       2 passed in 7.46s
[PASS] AC4 PATCH with wechat_unionid returns 422 (test assertion)
       2 passed in 5.13s
============================================================
ALL GATES: PASS
```

## 3. Migration + live server curl sequence (AC2 / AC3 / AC4 end-to-end)

Setup commands:

```bash
# PostgreSQL 16.9 @ 127.0.0.1:5433
DROP DATABASE IF EXISTS crm_2788; CREATE DATABASE crm_2788;
# migration (real DDL, incl. the partial unique index)
DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5433/crm_2788 alembic upgrade head
# CRM_INTERNAL_SERVICE_TOKEN also exported for the internal endpoints
python -m uvicorn crm.app:app --port 8080
```

Index verified present after migration:

```
[('crm_contacts_pkey',), ('ix_crm_contacts_org_id',), ('ix_crm_contacts_site_id',), ('ix_crm_contacts_company_id',), ('uq_crm_contacts_org_unionid_bound',)]
```

Full curl transcript (raw, from `evidence/curl_sequence.txt`; abridged JSON
bodies shown here for readability, full bodies in the evidence file):

```text
=== 1. create -> 201 ===
{"id":"fe5613ef-...","org_id":"00000000-0000-4000-8000-000000000001",...,"wechat_bind_status":"unbound",...}
HTTP 201

=== 2. PATCH with stale updated_at -> 409 CRM_CONFLICT ===
{"code":"CRM_CONFLICT","message":"Contact was modified by someone else; refresh and retry.","details":{"current_updated_at":"..."}}
HTTP 409

=== 3. PATCH wechat_unionid -> 422 CRM_IMMUTABLE_FIELD ===
{"code":"CRM_IMMUTABLE_FIELD","message":"WeChat identity fields cannot be modified via PATCH.","details":{"fields":["wechat_unionid"]}}
HTTP 422

=== 4. bind WITHOUT service token -> 403 CRM_FORBIDDEN (service callers only) ===
{"code":"CRM_FORBIDDEN","message":"Internal endpoints accept service callers only.","details":{"required_permission":"crm.contact.wechat_bind"}}
HTTP 403

=== 5. bind contact 1 with service token -> 200 bound ===
{...,"wechat_unionid":"unionid-demo-1","wechat_openid":"openid-demo-1","wechat_bind_status":"bound","wechat_bound_at":"...",...}
HTTP 200

=== 6. duplicate unionid bind on contact 2 -> 409 CRM_WECHAT_ALREADY_BOUND ===
{"code":"CRM_WECHAT_ALREADY_BOUND","message":"This unionid is already bound to another contact.","details":{"bound_contact_id":"..."}}
HTTP 409
--- re-read contact 1: first binding still unchanged (bound) ---
{...,"wechat_unionid":"unionid-demo-1","wechat_bind_status":"bound",...}
HTTP 200

=== 7. unbind contact 1 -> 200 revoked, unionid/openid cleared ===
{...,"wechat_unionid":null,"wechat_openid":null,"wechat_bind_status":"revoked","wechat_bound_at":null,...}
HTTP 200

=== 8. re-bind freed unionid to contact 2 -> 200 ===
{...,"wechat_unionid":"unionid-demo-1","wechat_bind_status":"bound",...}
HTTP 200

=== 9. soft delete contact 2 -> 204, then GET -> 404 CRM_CONTACT_NOT_FOUND ===
HTTP 204
{"code":"CRM_CONTACT_NOT_FOUND","message":"Contact not found.","details":{"contact_id":"..."}}
HTTP 404

=== 10. change history holds original unionid after unbind (psql) ===
  change_type  |  old_unionid
---------------+----------------
 wechat_bind   |
 wechat_unbind | unionid-demo-1
 wechat_bind   |
(3 rows)
```

## Test-to-AC mapping

| AC | Where |
|---|---|
| 1. Six endpoints, success+failure each, coverage >= 80% | all of `tests/test_contacts_crud.py` + `tests/test_wechat_binding.py` (43 tests, 99%) |
| 2. Duplicate unionid -> 409, first binding unchanged | `tests/test_wechat_binding.py::test_duplicate_bind_409_and_first_binding_unchanged` |
| 3. Unbind -> revoked, cleared, re-bindable | `tests/test_wechat_binding.py::test_unbind_revokes_clears_and_unionid_rebindable`, `::test_unbind_originals_survive_only_in_change_history` |
| 4. PATCH with wechat_unionid -> 422 | `tests/test_contacts_crud.py::test_patch_wechat_unionid_422_crm_immutable_field`, `::test_patch_wechat_openid_and_bind_status_422_individually_and_combined` |
