import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_inventory.db")
os.environ.setdefault("JWT_SECRET", "test-secret-that-is-long-enough-for-tests")
os.environ.setdefault("STAFF_INTEGRATION_TOKEN", "test-" + "staff-integration-token")
os.environ.setdefault("COMMAND_CENTER_INTEGRATION_TOKEN", "test-" + "command-center-integration-token")
os.environ.setdefault("ACCOUNTING_INTEGRATION_TOKEN", "test-" + "accounting-integration-token")

from pathlib import Path
os.environ.setdefault("RECIPE_REFERENCE_DIR", str(Path(__file__).parent / "fixtures/recipe-reference-assets"))

import pytest
from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.main import app
from app.models.user import User
from app.services.classification_defaults import ensure_operating_structure_defaults


@pytest.fixture(autouse=True)
def database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        ensure_operating_structure_defaults(db)
        db.add(
            User(
                email="owner@example.com",
                full_name="Owner",
                password_hash=hash_password("password123"),
                role="owner",
            )
        )
        db.commit()
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    return TestClient(app)
