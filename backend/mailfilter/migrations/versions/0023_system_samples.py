"""System statistics: one sample of CPU, memory, disks, load and database size per minute.

Revision ID: 0023_system_samples
Revises: 0022_cluster_roles
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0023_system_samples"
down_revision = "0022_cluster_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "system_sample",
        sa.Column("ts", sa.DateTime(timezone=True), primary_key=True),
        *[sa.Column(c, sa.Float) for c in ("cpu", "iowait", "load1", "load5", "load15")],
        *[sa.Column(c, sa.BigInteger) for c in ("mem_used", "mem_cache", "mem_total", "swap_used", "swap_total")],
        *[sa.Column(c, sa.Float) for c in ("disk_read_bps", "disk_write_bps", "disk_iops", "disk_busy",
                                           "net_rx_bps", "net_tx_bps")],
        sa.Column("db_size", sa.BigInteger),
        sa.Column("disks", JSONB),
        sa.Column("queue", JSONB),
    )


def downgrade() -> None:
    op.drop_table("system_sample")
