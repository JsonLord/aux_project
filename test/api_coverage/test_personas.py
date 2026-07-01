import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock
import os
import uuid

# We need to patch before importing app if we want to affect the singleton initialization
# but since they are already initialized, we patch the router's dependency.

from simulation_backend.app import app

client = TestClient(app)

@pytest.fixture(autouse=True)
def setup_env():
    os.environ["AUX_API_KEY"] = "test-secret-key"
    yield
    if "AUX_API_KEY" in os.environ:
        del os.environ["AUX_API_KEY"]

def test_get_personas_no_auth():
    response = client.get("/api/v1/personas")
    assert response.status_code == 401

def test_get_personas_bad_auth():
    response = client.get("/api/v1/personas", headers={"X-API-Key": "wrong-key"})
    assert response.status_code == 401

def test_get_personas_valid_auth():
    with patch("simulation_backend.core.persona_manager.PersonaManager.list_groups", return_value=[]):
        response = client.get("/api/v1/personas", headers={"X-API-Key": "test-secret-key"})
        assert response.status_code == 200
        assert "focus_groups" in response.json()

def test_generate_personas_validation():
    # Too short business description
    payload = {
        "business_description": "short",
        "customer_profile": "valid customer profile",
        "num_personas": 1
    }
    response = client.post(
        "/api/v1/personas/generate",
        json=payload,
        headers={"X-API-Key": "test-secret-key"}
    )
    assert response.status_code == 422

def test_get_focus_group_not_found():
    with patch("simulation_backend.core.persona_manager.PersonaManager.get_group", return_value=None):
        group_id = str(uuid.uuid4())
        response = client.get(f"/api/v1/personas/{group_id}", headers={"X-API-Key": "test-secret-key"})
        assert response.status_code == 404

def test_delete_focus_group_success():
    with patch("simulation_backend.core.persona_manager.PersonaManager.delete_group", return_value=True):
        group_id = str(uuid.uuid4())
        response = client.delete(f"/api/v1/personas/{group_id}", headers={"X-API-Key": "test-secret-key"})
        assert response.status_code == 200
        assert response.json()["success"] is True

def test_delete_focus_group_not_found():
    with patch("simulation_backend.core.persona_manager.PersonaManager.delete_group", return_value=False):
        group_id = str(uuid.uuid4())
        response = client.delete(f"/api/v1/personas/{group_id}", headers={"X-API-Key": "test-secret-key"})
        assert response.status_code == 404
