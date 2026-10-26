from datetime import date
from decimal import Decimal
import json
import urllib.parse
import urllib.request
from unittest.mock import patch

import pytest

from src.invoice.models import Invoice, LineItem, Party
from src.invoice.stripe_checkout import attach_checkout_session, create_checkout_session


def _invoice(subtotal: str = "2258.55") -> Invoice:
    return Invoice(
        invoice_id="1062",
        client_name="Test Client",
        client_email="billing@testclient.com",
        issue_date=date(2026, 10, 21),
        due_date=date(2026, 11, 20),
        bill_to=Party(name="Test Client", email="billing@testclient.com"),
        line_items=[
            LineItem(
                product="Retainer & Services",
                description="Monthly retainer and services",
                unit_price=Decimal(subtotal),
            )
        ],
    )


class _FakeResp:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def read(self) -> bytes:
        return self.data

    def __enter__(self) -> "_FakeResp":
        return self

    def __exit__(self, *_args: object) -> None:
        pass


def test_create_checkout_session_success(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_reqs: list[urllib.request.Request] = []

    def mock_urlopen(req: urllib.request.Request, timeout: int = 30) -> _FakeResp:
        del timeout
        captured_reqs.append(req)
        resp_data = {
            "id": "cs_test_session_abc123",
            "object": "checkout.session",
            "url": "https://checkout.stripe.com/c/pay/cs_test_session_abc123",
            "amount_total": 225855,
            "currency": "usd",
            "payment_status": "unpaid",
        }
        return _FakeResp(json.dumps(resp_data).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)

    inv = _invoice("2258.55")
    url = create_checkout_session(inv, secret_key="sk_test_mock_key")

    assert url == "https://checkout.stripe.com/c/pay/cs_test_session_abc123"
    assert len(captured_reqs) == 1
    req = captured_reqs[0]
    assert req.full_url == "https://api.stripe.com/v1/checkout/sessions"
    assert req.get_header("Authorization") == "Bearer sk_test_mock_key"
    assert req.get_header("Content-type") == "application/x-www-form-urlencoded"

    assert isinstance(req.data, bytes)
    parsed_body = urllib.parse.parse_qs(req.data.decode("utf-8"))
    assert parsed_body["mode"] == ["payment"]
    assert parsed_body["payment_method_types[0]"] == ["card"]
    assert parsed_body["payment_method_types[1]"] == ["us_bank_account"]
    assert parsed_body["line_items[0][price_data][unit_amount]"] == ["225855"]
    assert parsed_body["line_items[0][price_data][currency]"] == ["usd"]
    assert parsed_body["line_items[0][price_data][product_data][name]"] == ["Invoice 1062"]
    assert parsed_body["client_reference_id"] == ["1062"]
    assert parsed_body["metadata[invoice_id]"] == ["1062"]
    assert parsed_body["customer_email"] == ["billing@testclient.com"]


def test_attach_checkout_session(monkeypatch: pytest.MonkeyPatch) -> None:
    def mock_urlopen(_req: urllib.request.Request, timeout: int = 30) -> _FakeResp:
        del timeout
        resp_data = {"id": "cs_test_abc", "url": "https://checkout.stripe.com/c/pay/cs_test_abc"}
        return _FakeResp(json.dumps(resp_data).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)

    inv = _invoice("500.00")
    updated_inv = attach_checkout_session(inv, secret_key="sk_test_key")

    assert updated_inv.pay_url == "https://checkout.stripe.com/c/pay/cs_test_abc"
    assert updated_inv.subtotal == Decimal("500.00")
    assert updated_inv.invoice_id == "1062"


def test_zero_or_negative_total_raises() -> None:
    inv = _invoice("100.00").model_copy(update={"line_items": []})
    assert inv.subtotal == Decimal("0.00")
    with pytest.raises(ValueError, match="zero or negative"):
        create_checkout_session(inv, secret_key="sk_test_key")


def test_stripe_secret_resolved_from_1password(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def mock_resolve(value: str) -> str:
        seen.append(value)
        return "resolved_sk_test"

    def mock_urlopen(req: urllib.request.Request, timeout: int = 30) -> _FakeResp:
        del timeout
        assert req.get_header("Authorization") == "Bearer resolved_sk_test"
        return _FakeResp(json.dumps({"url": "https://stripe.com/pay"}).encode("utf-8"))

    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.setattr("src.invoice.stripe_checkout.resolve_secret", mock_resolve)
    monkeypatch.setattr(urllib.request, "urlopen", mock_urlopen)

    url = create_checkout_session(_invoice())
    assert url == "https://stripe.com/pay"
    assert seen == ["op://Private/autobean-stripe/secret key"]
