"""Plaid status probe describes keys and parses the API error without storing them."""

import io
import json
from urllib.error import HTTPError

from src.bank.status import credential_shape, probe_environment


def test_credential_shape_hides_the_value() -> None:
    assert credential_shape("  ") == "empty"
    assert credential_shape("op://Private/Plaid/password") == "unresolved 1Password reference"
    assert credential_shape("abcd1234") == "8 characters, 8 alphanumeric"


def test_probe_reports_a_plaid_error_without_the_secret(monkeypatch) -> None:
    monkeypatch.setattr("src.bank.status.plaid_credentials", lambda: ("client", "secret-value", "sandbox"))

    def fail(request, timeout):
        body = json.dumps(
            {"error_code": "INVALID_FIELD", "error_message": "secret must be a properly formatted, non-empty string"}
        ).encode()
        raise HTTPError(request.full_url, 400, "Bad Request", hdrs=None, fp=io.BytesIO(body))  # type: ignore[arg-type]

    monkeypatch.setattr("src.bank.status.urlopen", fail)
    probe = probe_environment("sandbox")
    assert probe.accepted is False
    assert probe.http_status == 400
    assert probe.error_code == "INVALID_FIELD"
    assert probe.secret_shape == "12 characters, 11 alphanumeric"
    assert probe.link_accepted is False
    assert "secret-value" not in probe.error_message
