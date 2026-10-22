"""Create Stripe hosted Checkout Sessions for invoices.

Autobean keeps the invoice PDF. Stripe only collects payment.
Uses the hosted full-page Checkout Session API (mode=payment) with Card and ACH enabled.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal
from typing import TYPE_CHECKING

from src.invoice.secrets import resolve_secret
from src.invoice.settings import STRIPE_SECRET_KEY

if TYPE_CHECKING:
    from src.invoice.models import Invoice

_STRIPE_API = "https://api.stripe.com/v1"
_DEFAULT_SUCCESS_URL = "https://bizkite.net/invoice/paid?session_id={CHECKOUT_SESSION_ID}"
_DEFAULT_CANCEL_URL = "https://bizkite.net/"


def create_checkout_session(
    invoice: Invoice,
    *,
    secret_key: str | None = None,
    success_url: str = _DEFAULT_SUCCESS_URL,
    cancel_url: str = _DEFAULT_CANCEL_URL,
) -> str:
    """Create a hosted Stripe Checkout Session for the invoice total. Returns the session URL."""
    if invoice.subtotal <= Decimal("0"):
        raise ValueError(f"Cannot create checkout session for zero or negative amount: {invoice.subtotal}")

    key = _resolve_stripe_key(secret_key)
    cents = int(round(invoice.subtotal * 100))

    email = invoice.client_email
    if not email and invoice.bill_to:
        email = invoice.bill_to.email

    params: list[tuple[str, str]] = [
        ("mode", "payment"),
        ("success_url", success_url),
        ("cancel_url", cancel_url),
        ("payment_method_types[0]", "card"),
        ("payment_method_types[1]", "us_bank_account"),
        ("client_reference_id", invoice.invoice_id),
        ("metadata[invoice_id]", invoice.invoice_id),
        ("line_items[0][quantity]", "1"),
        ("line_items[0][price_data][currency]", "usd"),
        ("line_items[0][price_data][unit_amount]", str(cents)),
        ("line_items[0][price_data][product_data][name]", f"Invoice {invoice.invoice_id}"),
    ]
    if email:
        params.append(("customer_email", email))

    data = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        f"{_STRIPE_API}/checkout/sessions",
        data=data,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise RuntimeError(f"Stripe Checkout Session creation failed ({exc.code}): {detail}") from exc

    result = json.loads(body)
    url = result.get("url")
    if not isinstance(url, str) or not url:
        raise RuntimeError(f"Stripe did not return a checkout session URL: {result}")
    return url


def attach_checkout_session(
    invoice: Invoice,
    *,
    secret_key: str | None = None,
    success_url: str = _DEFAULT_SUCCESS_URL,
    cancel_url: str = _DEFAULT_CANCEL_URL,
) -> Invoice:
    """Create a Stripe Checkout Session and return a copy of the invoice with pay_url set."""
    pay_url = create_checkout_session(
        invoice,
        secret_key=secret_key,
        success_url=success_url,
        cancel_url=cancel_url,
    )
    return invoice.model_copy(update={"pay_url": pay_url})


def _resolve_stripe_key(secret_key: str | None = None) -> str:
    raw = secret_key or os.environ.get("STRIPE_SECRET_KEY") or STRIPE_SECRET_KEY
    if not raw or not raw.strip():
        raise KeyError("STRIPE_SECRET_KEY is not configured")
    return resolve_secret(raw.strip())
