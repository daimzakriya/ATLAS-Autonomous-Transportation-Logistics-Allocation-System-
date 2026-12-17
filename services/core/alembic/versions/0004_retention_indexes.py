"""Indexes for the retention purge job (outbox, processed events, delivery attempts, resolved failures).

Revision ID: 0004
Revises: 0003
"""
from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_outbox_published", "outbox_events", ["published_at"],
                    postgresql_where=sa.text("published_at IS NOT NULL"))
    op.create_index("ix_processed_events_processed_at", "processed_events", ["processed_at"])
    op.create_index("ix_consumer_failures_resolved", "consumer_failures", ["updated_at"],
                    postgresql_where=sa.text("status = 'RESOLVED'"))
    op.create_index("ix_notification_delivery_done", "notification_delivery_attempts", ["updated_at"],
                    postgresql_where=sa.text("status IN ('SENT','FAILED')"))


def downgrade() -> None:
    op.drop_index("ix_notification_delivery_done", table_name="notification_delivery_attempts")
    op.drop_index("ix_consumer_failures_resolved", table_name="consumer_failures")
    op.drop_index("ix_processed_events_processed_at", table_name="processed_events")
    op.drop_index("ix_outbox_published", table_name="outbox_events")
