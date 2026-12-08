"""Guard against the ORM models and the Alembic migrations drifting apart.

If someone changes a model but forgets to generate a migration, this test fails and shows the diff.
"""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine

from leaselens.db.base import Base


def test_migrations_match_models(db_engine: Engine) -> None:
    with db_engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        diff = compare_metadata(context, Base.metadata)

    assert diff == [], (
        f"Models and migrations differ; run `alembic revision --autogenerate`:\n{diff}"
    )
