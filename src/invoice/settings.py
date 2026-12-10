"""Invoice delivery settings. Change these here until they are per-environment.

`INVOICE_MAIL_TRANSPORT` is one of `ses`, `smtp`, `google`, or `office365`.
An `INVOICE_MAIL_TRANSPORT` environment variable overrides this default.
SMTP transports read `INVOICE_SMTP_PASSWORD`. `smtp` also reads `INVOICE_SMTP_HOST`.

`office365` sends with Microsoft Graph because SMTP AUTH is disabled on the
BizKite tenant. The app secret is `INVOICE_GRAPH_CLIENT_SECRET`.

`INVOICE_DELIVERY_RECEIPT` asks Exchange for a delivery receipt on Graph sends.
The invoice email opening is `email_opening` on the client company, not a global setting.
"""

import os

INVOICE_FROM_EMAIL = os.environ.get("INVOICE_FROM_EMAIL", "mark@bizkite.net")
INVOICE_TEST_TO_EMAIL = os.environ.get("INVOICE_TEST_TO_EMAIL", "test@bizkite.net")
INVOICE_DELIVERY_RECEIPT = os.environ.get("INVOICE_DELIVERY_RECEIPT", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
INVOICE_PHONE = "+1 (714) 451-4350"
INVOICE_MAIL_TRANSPORT = "office365"
INVOICE_SMTP_HOST = ""
INVOICE_SMTP_PORT = 587
INVOICE_SMTP_PASSWORD = "op://Private/uztd22iayl55ykmsctxn7dkzyq/password"
INVOICE_SMTP_OTP = "op://Private/uztd22iayl55ykmsctxn7dkzyq/one-time password"
INVOICE_GRAPH_TENANT_ID = "c88be553-b873-43c6-9680-e8bfc14fe0c8"
INVOICE_GRAPH_CLIENT_ID = "fe87d8b3-74b9-49ca-aa19-ce4dbce1abc6"
INVOICE_GRAPH_CLIENT_SECRET = "op://Private/n5dbgzhawgmzc7b4422edlot7e/credential"
STRIPE_SECRET_KEY = "op://Private/autobean-stripe/secret key"
