"""Indexes for the dashboard over 30 days.

* first_seen with the columns the dashboard, trace list and stats count on:
  the aggregates then read a narrow index instead of every wide row (the
  Rspamd symbols make a trace_message row over a kilobyte)
* recipients refused as spam: the dashboard's "spam" category checks this for
  every rejected message

Revision ID: 0026_trace_dashboard_indexes
Revises: 0025_trace_last_seen_index
"""
from alembic import op

revision = "0026_trace_dashboard_indexes"
down_revision = "0025_trace_last_seen_index"
branch_labels = None
depends_on = None

INDEXES = {
    "trace_message_first_seen_cover":
        "trace_message (first_seen) INCLUDE (queue_id, direction, status, spam_action, sender)",
    "trace_recipient_spam":
        "trace_recipient (queue_id) WHERE explain IN ('rejected_spam', 'rejected_blocklist', 'rejected_sender_blocked')",
}


def upgrade() -> None:
    for name, spec in INDEXES.items():
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {spec}")


def downgrade() -> None:
    for name in INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {name}")
