"""Engine and session factory construction."""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def create_db_engine(database_url: str) -> Engine:
    """Create a connection-pooled engine. No connection is opened until first use."""
    # pool_pre_ping checks a pooled connection is alive before handing it out, so a database
    # restart causes one cheap reconnect instead of an error on the next request.
    return create_engine(database_url, pool_pre_ping=True)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    # expire_on_commit=False: objects stay readable after commit (e.g. to build the API response)
    # without triggering a surprise reload query.
    return sessionmaker(bind=engine, expire_on_commit=False)
