"""contacts and contact change history

Revision ID: 0001
Revises:
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "crm_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("title", sa.String(200), nullable=True),
        sa.Column("mobile", sa.String(50), nullable=True),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("member_identity", sa.String(100), nullable=True),
        sa.Column("wechat_unionid", sa.String(128), nullable=True),
        sa.Column("wechat_openid", sa.String(128), nullable=True),
        sa.Column("wechat_bind_status", sa.String(20), nullable=False),
        sa.Column("wechat_bound_at", sa.DateTime(timezone=True),
                  nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_crm_contacts_org_id", "crm_contacts", ["org_id"])
    op.create_index("ix_crm_contacts_site_id", "crm_contacts", ["site_id"])
    op.create_index("ix_crm_contacts_company_id", "crm_contacts",
                    ["company_id"])
    # Binding-uniqueness invariant: one live binding per (org_id, unionid).
    # Revoked and soft-deleted rows leave the index, freeing the unionid.
    op.create_index(
        "uq_crm_contacts_org_unionid_bound",
        "crm_contacts",
        ["org_id", "wechat_unionid"],
        unique=True,
        postgresql_where=sa.text(
            "wechat_bind_status = 'bound' AND deleted_at IS NULL"),
    )

    op.create_table(
        "crm_contact_change_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("crm_contacts.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("change_type", sa.String(40), nullable=False),
        sa.Column("old_values", postgresql.JSONB, nullable=True),
        sa.Column("new_values", postgresql.JSONB, nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_crm_contact_change_history_contact_id",
                    "crm_contact_change_history", ["contact_id"])
    op.create_index("ix_crm_contact_change_history_org_id",
                    "crm_contact_change_history", ["org_id"])
    op.create_index("ix_crm_contact_change_history_site_id",
                    "crm_contact_change_history", ["site_id"])


def downgrade() -> None:
    op.drop_table("crm_contact_change_history")
    op.drop_index("uq_crm_contacts_org_unionid_bound", table_name="crm_contacts")
    op.drop_index("ix_crm_contacts_company_id", table_name="crm_contacts")
    op.drop_index("ix_crm_contacts_site_id", table_name="crm_contacts")
    op.drop_index("ix_crm_contacts_org_id", table_name="crm_contacts")
    op.drop_table("crm_contacts")
