"""Pytest configuration for backend tests."""
from __future__ import annotations

import pytest

from backend.app.auth import Principal, get_current_principal
from backend.app.main import app


@pytest.fixture(autouse=True)
def _default_test_principal(request: pytest.FixtureRequest):
    """Provide an admin test-override principal for legacy non-auth tests.

    Tests marked with ``@pytest.mark.real_auth`` run with zero dependency overrides,
    exercising real authentication, session cookies/tokens, CSRF, and RBAC.
    """
    if request.node.get_closest_marker("real_auth") is not None:
        app.dependency_overrides.pop(get_current_principal, None)
        yield
        app.dependency_overrides.pop(get_current_principal, None)
        return

    async def _override_principal() -> Principal:
        return Principal(
            user_id="test-admin-override",
            username="test-admin",
            role="admin",
            permitted_source_ids=None,
            auth_method="test_override",
        )

    app.dependency_overrides[get_current_principal] = _override_principal
    yield
    app.dependency_overrides.pop(get_current_principal, None)
