import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock
from simulation_backend.app import app
import os
import uuid

client = TestClient(app)

@pytest.fixture(autouse=True)
def setup_env():
    os.environ["AUX_API_KEY"] = "test-secret-key"
    yield
    if "AUX_API_KEY" in os.environ:
        del os.environ["AUX_API_KEY"]

def test_get_simulations_no_auth():
    response = client.get("/api/v1/simulations")
    assert response.status_code == 401

def test_start_simulation_invalid_id():
    payload = {
        "focus_group_id": "not-a-uuid",
        "content_type": "url",
        "content_payload": "https://example.com"
    }
    response = client.post(
        "/api/v1/simulations",
        json=payload,
        headers={"X-API-Key": "test-secret-key"}
    )
    assert response.status_code == 422

def test_list_modes():
    # Public endpoint
    response = client.get("/api/v1/modes")
    assert response.status_code == 200
    assert "modes" in response.json()

def test_health():
    # Public endpoint
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

def test_list_simulations():
    with patch("simulation_backend.core.job_store.JobStore.list_all", return_value=[]):
        response = client.get("/api/v1/simulations", headers={"X-API-Key": "test-secret-key"})
        assert response.status_code == 200
        assert isinstance(response.json(), list)

def test_get_simulation_not_found():
    with patch("simulation_backend.core.job_store.JobStore.get", return_value=None):
        job_id = str(uuid.uuid4())
        response = client.get(f"/api/v1/simulations/{job_id}", headers={"X-API-Key": "test-secret-key"})
        assert response.status_code == 404

def test_cancel_simulation():
    with patch("simulation_backend.core.job_store.JobStore.cancel", return_value=True):
        job_id = str(uuid.uuid4())
        response = client.delete(f"/api/v1/simulations/{job_id}", headers={"X-API-Key": "test-secret-key"})
        assert response.status_code == 200
        assert response.json()["success"] is True
