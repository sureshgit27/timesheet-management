from fastapi.testclient import TestClient

from app.main import app
from app.core.config import settings


client = TestClient(app)

HEALTH_URL = f"{settings.API_V1_PREFIX}/health"


def test_root_endpoint():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["message"] == (
        "Timesheet Management API"
    )


def test_health_endpoint():
    response = client.get(HEALTH_URL)

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_health_application_name():
    response = client.get(HEALTH_URL)

    assert response.json()["application"] == (
        settings.APP_NAME
    )


def test_health_version():
    response = client.get(HEALTH_URL)

    assert response.json()["version"] == (
        settings.APP_VERSION
    )


def test_health_environment():
    response = client.get(HEALTH_URL)

    assert response.json()["environment"] == (
        settings.APP_ENV
    )


def test_unknown_endpoint():
    response = client.get("/unknown-endpoint")

    assert response.status_code == 404


def test_cors_allowed_origin():
    response = client.get(
        HEALTH_URL,
        headers={
            "Origin": settings.CORS_ORIGINS[0]
        },
    )

    assert response.headers[
        "access-control-allow-origin"
    ] == settings.CORS_ORIGINS[0]


def test_cors_disallowed_origin():
    response = client.get(
        HEALTH_URL,
        headers={
            "Origin": "https://untrusted.example"
        },
    )

    assert (
        "access-control-allow-origin"
        not in response.headers
    )


def test_cors_preflight():
    response = client.options(
        HEALTH_URL,
        headers={
            "Origin": settings.CORS_ORIGINS[0],
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": (
                "Authorization"
            ),
        },
    )

    assert response.status_code == 200
    assert response.headers[
        "access-control-allow-credentials"
    ] == "true"


def test_database_url_configuration():
    url = settings.database_url

    assert url.drivername == "mysql+pymysql"
    assert url.database == settings.DB_NAME
    assert url.username == settings.DB_USER
    assert url.port == settings.DB_PORT
