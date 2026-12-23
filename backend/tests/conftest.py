"""Pytest configuration for backend tests."""
from __future__ import annotations

import pytest

from backend.app.api import sessions as sessions_api
from backend.app.auth import Principal, authenticate_websocket, get_current_principal
from backend.app.main import app


@pytest.fixture(autouse=True)
def _default_test_principal(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    """Provide an admin test-override principal for legacy non-auth tests.

    Tests marked with ``@pytest.mark.real_auth`` run with zero dependency overrides,
    exercising real authentication, session cookies/tokens, CSRF, and RBAC.
    """
    if request.node.get_closest_marker("real_auth") is not None:
        app.dependency_overrides.pop(get_current_principal, None)
        monkeypatch.setattr(sessions_api, "authenticate_websocket", authenticate_websocket)
        yield
        app.dependency_overrides.pop(get_current_principal, None)
        return

    test_principal = Principal(
        user_id="test-admin-override",
        username="test-admin",
        role="admin",
        permitted_source_ids=None,
        auth_method="test_override",
    )

    async def _override_principal() -> Principal:
        return test_principal

    async def _override_ws_auth(_websocket, _db) -> Principal:
        return test_principal

    app.dependency_overrides[get_current_principal] = _override_principal
    monkeypatch.setattr(sessions_api, "authenticate_websocket", _override_ws_auth)
    yield
    app.dependency_overrides.pop(get_current_principal, None)
