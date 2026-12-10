"""Ask Plaid whether the sandbox and production keys are accepted.

Plaid does not expose the security-questionnaire state. ``/institutions/get``
checks the keys. ``/link/token/create`` checks whether Transactions Link is
allowed. Neither call connects a bank.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.error import HTTPError
from urllib.request import Request, urlopen

if TYPE_CHECKING:
    from collections.abc import Iterator

from src.adapters.plaid_source import PLAID_ENVIRONMENTS
from src.bank.credentials import plaid_credentials

ENVIRONMENTS = ("sandbox", "production")


@dataclass(frozen=True)
class CredentialProbe:
    """What Plaid said about one environment. Secrets are never included."""

    environment: str
    host: str
    client_id_shape: str
    secret_shape: str
    http_status: int | None
    error_code: str
    error_message: str
    accepted: bool
    link_http_status: int | None
    link_error_code: str
    link_error_message: str
    link_accepted: bool


def credential_shape(value: str) -> str:
    """Describe a credential without revealing it."""
    text = value.strip()
    if not text:
        return "empty"
    if text.startswith("op://"):
        return "unresolved 1Password reference"
    alphanumeric = sum(character.isalnum() for character in text)
    return f"{len(text)} characters, {alphanumeric} alphanumeric"


def probe_environment(environment: str, *, timeout: float = 30) -> CredentialProbe:
    """Resolve that environment's keys and call Plaid."""
    host = PLAID_ENVIRONMENTS.get(environment)
    if host is None:
        raise ValueError(f"Unknown Plaid environment: {environment!r}")
    with _environment(environment):
        client_id, secret, resolved = plaid_credentials()
    if resolved != environment:
        raise RuntimeError(f"Credential lookup returned {resolved!r}")
    status, code, message = _post(
        host,
        "/institutions/get",
        {"count": 1, "offset": 0, "country_codes": ["US"]},
        client_id,
        secret,
        timeout=timeout,
    )
    link_status, link_code, link_message = (None, "", "")
    if status == 200 and not code:
        link_status, link_code, link_message = _post(
            host,
            "/link/token/create",
            {
                "client_name": "Autobean",
                "language": "en",
                "country_codes": ["US"],
                "user": {"client_user_id": "autobean-status"},
                "products": ["transactions"],
            },
            client_id,
            secret,
            timeout=timeout,
        )
    return CredentialProbe(
        environment=environment,
        host=host,
        client_id_shape=credential_shape(client_id),
        secret_shape=credential_shape(secret),
        http_status=status,
        error_code=code,
        error_message=message,
        accepted=status == 200 and not code,
        link_http_status=link_status,
        link_error_code=link_code,
        link_error_message=link_message,
        link_accepted=link_status == 200 and not link_code,
    )


def _post(
    host: str,
    path: str,
    body: dict[str, object],
    client_id: str,
    secret: str,
    *,
    timeout: float,
) -> tuple[int | None, str, str]:
    payload = {"client_id": client_id, "secret": secret, **body}
    request = Request(
        f"{host}{path}",
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "PLAID-CLIENT-ID": client_id,
            "PLAID-SECRET": secret,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            response.read()
            return response.status, "", ""
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, "", "Plaid returned a non-JSON error"
        return exc.code, str(body.get("error_code") or ""), str(body.get("error_message") or "")
    except OSError as exc:
        return None, "", str(exc)


@contextmanager
def _environment(environment: str) -> Iterator[None]:
    """Select one Plaid environment without keeping the other environment's secret."""
    previous = {name: os.environ.get(name) for name in ("PLAID_ENVIRONMENT", "PLAID_SECRET", "PLAID_CLIENT_ID")}
    os.environ["PLAID_ENVIRONMENT"] = environment
    os.environ.pop("PLAID_SECRET", None)
    os.environ.pop("PLAID_CLIENT_ID", None)
    try:
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
