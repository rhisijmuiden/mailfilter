"""Index on trace_message.last_seen.

The live view on the dashboard (polled every 5 seconds) lists the messages with
the newest activity, and the trace collector's retention deletes by last_seen.
Without an index both sort or scan the whole recent part of the table.

Revision ID: 0025_trace_last_seen_index
Revises: 0024_user_contact_email
"""
from alembic import op

revision = "0025_trace_last_seen_index"
down_revision = "0024_user_contact_email"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS trace_message_last_seen ON trace_message (last_seen DESC)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS trace_message_last_seen")
