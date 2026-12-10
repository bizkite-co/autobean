import os

import pytest

from src.bank.credentials import (
    PLAID_CLIENT_ID_UAT,
    PLAID_SECRET_PROD,
    PLAID_SECRET_UAT,
    plaid_credentials,
)
from src.invoice import secrets


@pytest.fixture(autouse=True)
def _clear_op_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    secrets._CACHE.clear()
    monkeypatch.delenv("AUTOBEAN_CONTEXT", raising=False)


def test_uat_secret_comes_from_1password_when_the_environment_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLAID_SECRET", raising=False)
    monkeypatch.setenv("PLAID_CLIENT_ID", "client")
    monkeypatch.setenv("PLAID_ENVIRONMENT", "sandbox")

    def read_op(*refs: str) -> list[str]:
        assert refs == (PLAID_SECRET_UAT,)
        return ["uat-secret"]

    monkeypatch.setattr("src.bank.credentials.resolve_secret", lambda value: read_op(value)[0])
    client_id, secret, environment = plaid_credentials()
    assert client_id == "client"
    assert secret == "uat-secret"
    assert environment == "sandbox"


def test_production_secret_uses_the_password_field(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLAID_SECRET", raising=False)
    monkeypatch.setenv("PLAID_CLIENT_ID", "client")
    monkeypatch.setenv("PLAID_ENVIRONMENT", "production")
    seen: list[str] = []
    monkeypatch.setattr("src.bank.credentials.resolve_secret", lambda value: seen.append(value) or "prod-secret")
    assert plaid_credentials()[1] == "prod-secret"
    assert seen == [PLAID_SECRET_PROD]


def test_production_context_ignores_the_sandbox_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOBEAN_CONTEXT", "production")
    monkeypatch.setenv("PLAID_ENVIRONMENT", "sandbox")
    monkeypatch.setenv("PLAID_SECRET", PLAID_SECRET_UAT)
    monkeypatch.setenv("PLAID_CLIENT_ID", "sandbox-client")
    seen: list[tuple[str, ...]] = []

    def read_op(*refs: str) -> list[str]:
        seen.append(refs)
        return ["client-id", "prod-secret"]

    monkeypatch.setattr("src.bank.credentials.read_op", read_op)
    client_id, secret, environment = plaid_credentials()
    assert seen == [(PLAID_CLIENT_ID_UAT, PLAID_SECRET_PROD)]
    assert client_id == "client-id"
    assert secret == "prod-secret"
    assert environment == "production"


def test_environment_reference_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLAID_SECRET", "op://Private/Plaid/custom")
    monkeypatch.setenv("PLAID_CLIENT_ID", "client")
    monkeypatch.delenv("PLAID_ENVIRONMENT", raising=False)
    monkeypatch.setattr("src.bank.credentials.resolve_secret", lambda value: f"resolved:{value}")
    _, secret, environment = plaid_credentials()
    assert secret == "resolved:op://Private/Plaid/custom"
    assert environment == "production"
    assert "PLAID_SECRET" in os.environ


def test_unset_client_id_and_secret_are_read_together(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLAID_SECRET", raising=False)
    monkeypatch.delenv("PLAID_CLIENT_ID", raising=False)
    monkeypatch.setenv("PLAID_ENVIRONMENT", "sandbox")
    seen: list[tuple[str, ...]] = []

    def read_op(*refs: str) -> list[str]:
        seen.append(refs)
        return ["client-id", "uat-secret"]

    monkeypatch.setattr("src.bank.credentials.read_op", read_op)
    client_id, secret, environment = plaid_credentials()
    assert seen == [(PLAID_CLIENT_ID_UAT, PLAID_SECRET_UAT)]
    assert client_id == "client-id"
    assert secret == "uat-secret"
    assert environment == "sandbox"
