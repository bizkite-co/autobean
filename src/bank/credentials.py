"""Plaid API credentials. `op://` secrets unlock through Windows Hello once."""

from __future__ import annotations

import os

from src.books import autobean_context
from src.invoice.secrets import read_op, resolve_secret

PLAID_SECRET_PROD = "op://Private/Plaid/PROD/password"
PLAID_SECRET_UAT = "op://Private/Plaid/UAT/password"
PLAID_CLIENT_ID_UAT = "op://Private/Plaid/UAT/client-id"


def plaid_credentials() -> tuple[str, str, str]:
    """Return the client id, secret, and environment for this shell.

    ``AUTOBEAN_CONTEXT`` selects the book and ignores ``PLAID_SECRET`` and
    ``PLAID_ENVIRONMENT``, so the sandbox secret cannot be sent to production.
    Production uses ``op://Private/Plaid/PROD/password``. Sandbox uses
    ``op://Private/Plaid/UAT/password``. The client id is
    ``op://Private/Plaid/UAT/client-id``.

    With no context, an unset environment is production. A value already set
    in the environment wins, including an ``op://`` reference.
    """
    context = autobean_context()
    if context:
        client_id = PLAID_CLIENT_ID_UAT
        environment = context
        secret_ref = PLAID_SECRET_PROD if context == "production" else PLAID_SECRET_UAT
    else:
        client_id = os.environ.get("PLAID_CLIENT_ID", "").strip() or PLAID_CLIENT_ID_UAT
        environment = os.environ.get("PLAID_ENVIRONMENT", "production").strip() or "production"
        configured = os.environ.get("PLAID_SECRET", "").strip()
        if configured:
            secret_ref = configured
        elif environment == "production":
            secret_ref = PLAID_SECRET_PROD
        else:
            secret_ref = PLAID_SECRET_UAT

    if client_id.startswith("op://") and secret_ref.startswith("op://"):
        client_id, secret = read_op(client_id, secret_ref)
    else:
        secret = resolve_secret(secret_ref)
        if client_id.startswith("op://"):
            client_id = resolve_secret(client_id)
    return client_id, secret, environment
