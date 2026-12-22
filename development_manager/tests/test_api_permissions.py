import uuid

import pytest
from fastapi.testclient import TestClient

from jarvis.gateway.api import auth, server
from jarvis.gateway.api.api_keys import ApiKeyStore

from development_manager.security.approval_system import (
    ApprovalRequest,
    ApprovalDecision,
)


@pytest.fixture
def permission_client(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")
    monkeypatch.setenv("JARVIS_PASSWORD", "test-owner-password")

    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    key = store.create("automation-client")

    monkeypatch.setattr(
        auth,
        "get_api_key_store",
        lambda: store,
    )

    with TestClient(
        server.app,
        base_url="https://testserver",
    ) as client:
        yield client, key


@pytest.mark.parametrize("action", ["grant", "reject"])
def test_api_key_cannot_resolve_approval(
    permission_client, monkeypatch, action
):
    client, key = permission_client

    req_id = str(uuid.uuid4())
    req = ApprovalRequest(
        request_id=req_id,
        reason="Critical operation",
    )

    monkeypatch.setitem(
        server.approval_system._requests,
        req_id,
        req,
    )

    response = client.post(
        f"/api/approvals/{req_id}/{action}",
        headers={"X-API-Key": key},
    )

    assert response.status_code == 403
    assert req.decision == ApprovalDecision.PENDING


@pytest.mark.parametrize(
    "action,expected",
    [
        ("grant", ApprovalDecision.GRANTED),
        ("reject", ApprovalDecision.REJECTED),
    ],
)
def test_owner_can_resolve_approval(
    permission_client, monkeypatch, action, expected
):
    client, _ = permission_client

    response = client.post(
        "/api/auth/login",
        json={"password": "test-owner-password"},
    )

    assert response.status_code == 200

    req_id = str(uuid.uuid4())
    req = ApprovalRequest(
        request_id=req_id,
        reason="Critical operation",
    )

    monkeypatch.setitem(
        server.approval_system._requests,
        req_id,
        req,
    )

    response = client.post(
        f"/api/approvals/{req_id}/{action}",
    )

    assert response.status_code == 200
    assert req.decision == expected
