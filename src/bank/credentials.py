"""Plaid API credentials. `op://` secrets unlock through Windows Hello once."""

from __future__ import annotations

import os

from src.invoice.secrets import read_op, resolve_secret

PLAID_SECRET_PROD = "op://Private/Plaid/PROD/password"
PLAID_SECRET_UAT = "op://Private/Plaid/UAT/password"
PLAID_CLIENT_ID_UAT = "op://Private/Plaid/UAT/client-id"


def plaid_credentials() -> tuple[str, str, str]:
    """Return the client id, secret, and environment for this shell.

    Production uses ``op://Private/Plaid/PROD/password`` when ``PLAID_SECRET`` is unset.
    An unset environment is production and uses that production password.
    Every other environment uses ``op://Private/Plaid/UAT/password``.
    An unset client id uses ``op://Private/Plaid/UAT/client-id``.
    A value already set in the environment wins, including an ``op://`` reference.
    """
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
