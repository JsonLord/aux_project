"""
API Key authentication dependency.
"""
import os
from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

API_KEY_NAME = "X-API-Key"
api_key_header = APIKeyHeader(name=API_KEY_NAME, auto_error=False)

def get_api_key(
    api_key_header: str = Security(api_key_header),
) -> str:
    """
    Validate the X-API-Key header against the AUX_API_KEY environment variable.
    """
    expected_key = os.getenv("AUX_API_KEY")

    # If no key is configured in the environment, we allow access (for local dev)
    # but in production this should be strictly enforced.
    if not expected_key:
        return api_key_header or "unconfigured"

    if api_key_header == expected_key:
        return api_key_header

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing API Key",
    )
