"""Shared test fixtures."""
import pytest
from sqlalchemy.orm import Session

from app.db import engine


@pytest.fixture
def db_session():
    """A database session inside a transaction that is ALWAYS rolled back: tests leave no data behind."""
    if engine is None:
        pytest.skip("DATABASE_URL not set")
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()