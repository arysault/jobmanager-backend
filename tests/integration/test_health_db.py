import os

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

pytestmark = pytest.mark.integration

REQUIRE_DB = bool(os.environ.get("REQUIRE_DB"))


def test_health_against_real_database() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/health")
    if response.status_code == 503 and not REQUIRE_DB:
        pytest.skip("database unreachable (set REQUIRE_DB=1 to make this fail)")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"
