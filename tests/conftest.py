"""Shared pytest fixtures using an isolated in-memory database per test."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401 - ensures ORM tables register on Base.metadata
from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def db_session_factory():
    """Create a fresh in-memory SQLite database for each test function."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    try:
        yield TestingSession
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def db_session(db_session_factory):
    """Provide a direct SQLAlchemy session for DB-constraint tests."""
    session = db_session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_session_factory):
    """Provide a FastAPI TestClient wired to the isolated test database."""

    def _override_get_db():
        db = db_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture()
def rahul_payload() -> dict:
    """Reusable clean baseline record for deduplication tests."""
    return {
        "full_name": "Rahul Sharma",
        "email": "rahul.sharma@gmail.com",
        "phone": "+91 98765-43210",
        "city": "Pune",
        "organization": "CodeAlpha",
    }
