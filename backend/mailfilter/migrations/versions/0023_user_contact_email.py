"""Users: an e-mail address for password resets when the login is a plain user name (admin).

Revision ID: 0023_user_contact_email
Revises: 0022_cluster_roles
"""
import sqlalchemy as sa
from alembic import op

revision = "0023_user_contact_email"
down_revision = "0022_cluster_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("app_user", sa.Column("contact_email", sa.String(320), nullable=True))


def downgrade() -> None:
    op.drop_column("app_user", "contact_email")
