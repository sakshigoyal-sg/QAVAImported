"""Contract for the shared authenticated legacy JSON request dependency."""
import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from core.api_routes.request_bodies import LooseBody, validated_body
from core.auth import get_current_user


class RequestBody(LooseBody):
    count: int = 5


@pytest.fixture
def client():
    app = FastAPI()

    def authenticate():
        return {"id": 1}

    app.dependency_overrides[get_current_user] = authenticate

    @app.post("/optional")
    def optional(body=Depends(validated_body(RequestBody))):
        return body

    @app.post("/required")
    def required(body=Depends(validated_body(RequestBody, required=True))):
        return body

    return TestClient(app)


def test_optional_body_preserves_extra_fields_and_excludes_unsent_defaults(client):
    assert client.post("/optional", json={"old_field": "value"}).json() == {"old_field": "value"}
    assert client.post("/optional", content=b"  ").json() == {}
    assert client.post("/optional", json={"count": "6"}).json() == {"count": 6}


@pytest.mark.parametrize(
    "content,error",
    [
        (b"", "Request body is required"),
        (b"{", "Request body must be valid JSON"),
        (b"[]", "Request body must be a JSON object"),
    ],
)
def test_required_body_validation(client, content, error):
    response = client.post("/required", content=content)
    assert response.status_code == 422
    assert response.json() == {"detail": error}


def test_type_errors_are_field_scoped(client):
    response = client.post("/required", json={"count": "none"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["count"]


def test_authentication_precedes_legacy_json_validation(client):
    def unauthenticated():
        raise HTTPException(status_code=401, detail="Unauthorized")

    client.app.dependency_overrides[get_current_user] = unauthenticated
    response = client.post("/required", content=b"{")
    assert response.status_code == 401
