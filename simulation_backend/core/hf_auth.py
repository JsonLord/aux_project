"""
Hugging Face sign-in / identity resolution.

Two complementary paths, both yielding a stable ``workspace_id`` of the form
``hf:<username>``:

1. **Space OAuth (website).** When the SaaS runs as a Hugging Face Space with
   OAuth enabled (``hf_oauth: true`` in the Space README), the logged-in user is
   available to the Gradio UI via ``gr.LoginButton`` / ``OAuthProfile``. The UI
   passes that username to :func:`workspace_id_for_hf`.

2. **HF token (API / MCP).** Programmatic clients (and agents) send their HF
   token as ``Authorization: Bearer hf_xxx``. We verify it with
   ``huggingface_hub.whoami`` to recover the username.

The verifier is injected (``set_token_verifier``) so the logic is unit-testable
without network access and so the live ``huggingface_hub`` import stays lazy.
"""
from __future__ import annotations

import logging
from typing import Callable, Optional

log = logging.getLogger("simulation_backend.hf_auth")

#: An HF user access token always starts with this prefix.
HF_TOKEN_PREFIX = "hf_"

#: Signature: token -> username (or None if the token is invalid).
TokenVerifier = Callable[[str], Optional[str]]


def workspace_id_for_hf(username: str) -> str:
    """Stable workspace id for a Hugging Face account."""
    return f"hf:{username.strip().lower()}"


def is_hf_token(token: Optional[str]) -> bool:
    return bool(token) and token.startswith(HF_TOKEN_PREFIX)


def _default_verifier(token: str) -> Optional[str]:
    """Verify an HF token against the Hub and return the username.

    Imported lazily so the package works without ``huggingface_hub`` installed
    (e.g. in CI), and so unit tests can swap in a fake verifier.
    """
    try:
        from huggingface_hub import whoami  # type: ignore
    except ImportError:
        log.warning("huggingface_hub not installed; cannot verify HF tokens.")
        return None
    try:
        info = whoami(token=token)
        return info.get("name") or info.get("email")
    except Exception as exc:  # noqa: BLE001 - any auth failure → unauthenticated
        log.info("HF token verification failed: %s", exc)
        return None


_verifier: TokenVerifier = _default_verifier


def set_token_verifier(verifier: TokenVerifier) -> None:
    """Override the HF token verifier (used in tests)."""
    global _verifier
    _verifier = verifier


def resolve_hf_workspace(token: Optional[str]) -> Optional[str]:
    """Resolve an HF bearer token to a ``hf:<username>`` workspace id, or None."""
    if not is_hf_token(token):
        return None
    username = _verifier(token)  # type: ignore[arg-type]
    if not username:
        return None
    return workspace_id_for_hf(username)
