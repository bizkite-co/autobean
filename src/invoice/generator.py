import json
import subprocess
from pathlib import Path

from weasyprint import HTML

from .models import Invoice


def render_invoice_html(invoice: Invoice, template_dir: str | Path = "templates") -> str:
    """Render an invoice with the Nunjucks template. Line descriptions are Markdown."""
    template = Path(template_dir) / "invoice.njk"
    if not template.is_file():
        raise FileNotFoundError(template)
    script = Path(__file__).with_name("render_njk.cjs")
    payload = json.dumps(invoice.model_dump(mode="json"))
    try:
        completed = subprocess.run(
            ["node", str(script), str(template.resolve())],
            input=payload,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("node is required to render Nunjucks invoice templates") from exc
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "nunjucks render failed"
        raise RuntimeError(detail)
    return completed.stdout


def generate_invoice_pdf(invoice: Invoice, template_dir: str | Path = "templates") -> bytes:
    """Render an Invoice to PDF bytes.

    Markdown line descriptions are rendered inside ``invoice.njk``, then WeasyPrint
    writes the PDF. ``template_dir`` must contain ``invoice.njk`` and ``invoice.css``.
    """
    html = render_invoice_html(invoice, template_dir)
    base_url = str(Path(template_dir).resolve())
    pdf = HTML(string=html, base_url=base_url).write_pdf()
    if not isinstance(pdf, bytes):
        raise RuntimeError("WeasyPrint returned no PDF bytes")
    return pdf
