"""Readiness contract tests: no live database required."""
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.api.v1 import router


app = FastAPI()
app.include_router(router.api_router, prefix="/api/v1")
client = TestClient(app)


def test_readiness_connected(monkeypatch):
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    connection.execute.return_value.scalars.return_value.first.return_value = "0001_timesheet_schema"
    monkeypatch.setattr(router, "engine", engine)
    response = client.get("/api/v1/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "connected"}


def test_readiness_unmigrated(monkeypatch):
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    connection.execute.return_value.scalars.return_value.first.return_value = None
    monkeypatch.setattr(router, "engine", engine)
    response = client.get("/api/v1/ready")
    assert response.status_code == 503
    assert response.json()["database"] == "unmigrated"


def test_readiness_unavailable(monkeypatch):
    engine = MagicMock()
    engine.connect.side_effect = OperationalError(None, None, Exception("private database details"))
    monkeypatch.setattr(router, "engine", engine)
    response = client.get("/api/v1/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not ready", "database": "unavailable"}
    assert "private database details" not in response.text
