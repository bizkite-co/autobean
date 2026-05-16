from .models import Invoice


def generate_invoice_pdf(invoice: Invoice, template_dir: str = "templates") -> bytes:
    """Render an Invoice to PDF bytes.

    Args:
        invoice: Invoice dataclass with line items, client info, etc.
        template_dir: Directory containing invoice HTML/CSS templates.

    Returns:
        PDF bytes ready for S3 storage or SES attachment.

    Raises:
        NotImplementedError: Stub for Phase 4.
    """
    raise NotImplementedError("Phase 4 — implement Jinja2 rendering and WeasyPrint PDF generation")
