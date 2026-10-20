"""Invoice delivery settings. Change these here until they are per-environment.

`INVOICE_MAIL_TRANSPORT` is one of `ses`, `smtp`, `google`, or `office365`.
An `INVOICE_MAIL_TRANSPORT` environment variable overrides this default.
SMTP transports read `INVOICE_SMTP_PASSWORD`. `smtp` also reads `INVOICE_SMTP_HOST`.
"""

INVOICE_FROM_EMAIL = "mark@bizkite.net"
INVOICE_TEST_TO_EMAIL = "test@bizkite.net"
INVOICE_MAIL_TRANSPORT = "office365"
INVOICE_SMTP_HOST = ""
INVOICE_SMTP_PORT = 587
