"""A driver and a truck can each have only one running (IN_PROGRESS/PAUSED) trip.

Revision ID: 0005
Revises: 0004
"""
from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RUNNING = "status IN ('IN_PROGRESS','PAUSED')"


def upgrade() -> None:
    conn = op.get_bind()
    for col in ("driver_id", "vehicle_id"):
        dupes = conn.execute(sa.text(
            f"SELECT {col}, string_agg(reference, ', ' ORDER BY created_at) FROM trips "  # noqa: S608 - fixed identifiers
            f"WHERE {RUNNING} GROUP BY {col} HAVING count(*) > 1")).all()
        if dupes:
            listing = "; ".join(f"{r[0]}: {r[1]}" for r in dupes)
            raise RuntimeError(
                f"Cannot enforce one running trip per {col.removesuffix('_id')}: these run concurrently: {listing}. "
                "Complete, hand over or cancel the stale trips first (see docs/review/TECHNICAL_REVIEW.md, D1).")
    op.create_index("uq_trips_one_running_per_driver", "trips", ["driver_id"], unique=True,
                    postgresql_where=sa.text(RUNNING))
    op.create_index("uq_trips_one_running_per_vehicle", "trips", ["vehicle_id"], unique=True,
                    postgresql_where=sa.text(RUNNING))


def downgrade() -> None:
    op.drop_index("uq_trips_one_running_per_vehicle", table_name="trips")
    op.drop_index("uq_trips_one_running_per_driver", table_name="trips")
