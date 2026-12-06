"""Test fixtures.

Real PostgreSQL 16 (per the ticket's unified conventions): a disposable
database is created per test session, migrations run via Alembic
(`alembic upgrade head` — never Base.metadata.create_all), and tables are
truncated between tests. No SQLite fallback anywhere.

crm.db reads DATABASE_URL at import time; the autouse session fixture sets it
before any test module imports the app, so the app always talks to the
disposable test database.
"""
from __future__ import annotations

import os

import pytest

TEST_DB_NAME = "crm_2788_test"
ADMIN_URL = os.environ.get(
    "CRM_TEST_ADMIN_URL",
    "postgresql+psycopg://postgres@127.0.0.1:5433/postgres",
)
TEST_DB_URL = os.environ.get(
    "DATABASE_URL",
    f"postgresql+psycopg://postgres@127.0.0.1:5433/{TEST_DB_NAME}",
)


def _create_database(admin_url: str, dbname: str) -> None:
    from sqlalchemy import create_engine, text

    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{dbname}"'))
    admin.dispose()


def _drop_database(admin_url: str, dbname: str) -> None:
    from sqlalchemy import create_engine, text

    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)'))
    admin.dispose()


def _run_migrations(db_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(repo_root, "alembic.ini"))
    cfg.set_main_option("script_location",
                        os.path.join(repo_root, "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def pg_database():
    dbname = TEST_DB_URL.rsplit("/", 1)[-1]
    _create_database(ADMIN_URL, dbname)
    os.environ["DATABASE_URL"] = TEST_DB_URL
    os.environ.setdefault("CRM_INTERNAL_SERVICE_TOKEN",
                          "internal-service-token-fictional")
    _run_migrations(TEST_DB_URL)
    yield TEST_DB_URL
    _drop_database(ADMIN_URL, dbname)


@pytest.fixture(autouse=True)
def _truncate_tables(engine):
    from sqlalchemy import text

    yield
    with engine.begin() as conn:
        conn.execute(text(
            "TRUNCATE crm_contact_change_history, crm_contacts CASCADE"))


@pytest.fixture()
def engine(pg_database):
    from crm.db import engine as app_engine

    yield app_engine
    app_engine.dispose()


@pytest.fixture()
def client(engine, pg_database):
    """httpx (via TestClient) bound to the ASGI app; crm.db has already read
    DATABASE_URL from the environment and points at the disposable DB."""
    from fastapi.testclient import TestClient

    from crm.app import app

    with TestClient(app) as c:
        yield c


ORG = "00000000-0000-4000-8000-000000000001"
OTHER_ORG = "00000000-0000-4000-8000-0000000000aa"
HEADERS = {"X-Org-Id": ORG}
OTHER_ORG_HEADERS = {"X-Org-Id": OTHER_ORG}
SERVICE_TOKEN = "internal-service-token-fictional"
SERVICE_HEADERS = {"X-Org-Id": ORG, "X-Service-Token": SERVICE_TOKEN}
BAD_TOKEN_HEADERS = {"X-Org-Id": ORG, "X-Service-Token": "wrong-token"}


def make_contact_payload(**overrides) -> dict:
    payload = {
        "company_id": "00000000-0000-4000-8000-000000000010",
        "name": "Zhang San (fictional)",
        "title": "Procurement Lead",
        "mobile": "13800000000",
        "email": "zhangsan.fictional@example.com",
        "member_identity": "member_gold",
    }
    payload.update(overrides)
    return {k: v for k, v in payload.items() if v is not None}


def create_contact(client, headers=HEADERS, **overrides) -> dict:
    resp = client.post("/api/crm/contacts",
                       json=make_contact_payload(**overrides),
                       headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def bind(client, contact_id, unionid, openid="o-x-1", headers=None):
    return client.post(f"/api/crm/contacts/{contact_id}/wechat-binding",
                       json={"unionid": unionid, "openid": openid},
                       headers=headers or SERVICE_HEADERS)
