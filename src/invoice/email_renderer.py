"""Render QuickBooks-style HTML and plain-text invoice email bodies."""

import html
import re
from datetime import date
from decimal import Decimal

from markdown_it import MarkdownIt

from src.invoice.models import Invoice

_md = MarkdownIt("commonmark", {"html": False, "breaks": True})

MONO_FONT = "font-family: ui-monospace, 'Cascadia Code', 'Source Code Pro', Menlo, Monaco, Consolas, 'Liberation Mono', 'Courier New', monospace; font-variant-numeric: tabular-nums;"


def format_money(value: Decimal | float | int | str) -> str:
    """Format a monetary amount as currency, e.g. '$2,258.55'."""
    amount = Decimal(str(value))
    return f"${amount:,.2f}"


def wrap_money_spans(html_content: str) -> str:
    """Wrap dollar amounts in a modern monospace font style."""
    return re.sub(
        r"(\$\d{1,3}(?:,\d{3})*(?:\.\d{2})?|\$\d+)",
        rf'<span style="{MONO_FONT}">\1</span>',
        html_content,
    )


def format_date(d: date) -> str:
    """Format a date as 'November 30, 2026'."""
    return d.strftime("%B %d, %Y")


def render_invoice_email(invoice: Invoice) -> tuple[str, str]:
    """Render plain-text and responsive HTML email bodies for an invoice.

    Returns:
        tuple[str, str]: (plain_text_body, html_body)
    """
    plain = render_plain_text(invoice)
    rich_html = render_html(invoice)
    return plain, rich_html


def render_plain_text(invoice: Invoice) -> str:
    """Render a clean plain-text email body."""
    client_name = invoice.resolved_bill_to().name or invoice.client_name
    lines = [
        f"Dear {client_name},",
        "",
    ]
    if invoice.opening:
        lines.extend([invoice.opening, ""])
    if invoice.notes:
        lines.extend([f"Note: {invoice.notes}", ""])
    lines.extend([
        "=" * 50,
        f"INVOICE {invoice.invoice_id}",
        "=" * 50,
        f"Bill To:     {client_name}",
        f"Issue Date:  {format_date(invoice.issue_date)}",
    ])

    if invoice.service_period:
        lines.append(f"Coverage:    {invoice.service_period}")
    if invoice.payment_terms:
        lines.append(f"Terms:       {invoice.payment_terms}")

    lines.extend([
        f"Due Date:    {format_date(invoice.due_date)}",
        f"Total Due:   {format_money(invoice.subtotal)}",
    ])

    if invoice.pay_url:
        lines.extend([
            "",
            f"Pay Online:  {invoice.pay_url}",
            "(Pay securely by Credit Card or US Bank Transfer via Stripe)",
        ])

    lines.extend([
        "=" * 50,
        "",
        "LINE ITEMS & WORK DETAILS",
        "-" * 50,
    ])

    for i, item in enumerate(invoice.line_items, 1):
        product_title = item.product or f"Item {i}"
        lines.extend([
            f"\n{i}. {product_title} — {format_money(item.total)}",
            item.description.strip(),
        ])

    if invoice.payment_methods and not invoice.pay_url:
        lines.extend([
            "",
            "Payment Instructions:",
            *[f"• {m}" for m in invoice.payment_methods],
        ])

    issuer_name = invoice.issuer.name if invoice.issuer else "BizKite LLC"
    lines.extend([
        "",
        "Have a great day!",
        issuer_name,
    ])

    if invoice.issuer:
        if invoice.issuer.address_lines:
            lines.append(", ".join(invoice.issuer.address_lines))
        contact_bits = [b for b in [invoice.issuer.email, invoice.issuer.phone, invoice.issuer.website] if b]
        if contact_bits:
            lines.append(" | ".join(contact_bits))

    lines.extend([
        "",
        f"(A PDF copy of Invoice {invoice.invoice_id} is attached to this email.)",
        "",
    ])

    return "\n".join(lines)


def render_html(invoice: Invoice) -> str:
    """Render a QuickBooks-style responsive HTML email body."""
    client_name = html.escape(invoice.resolved_bill_to().name or invoice.client_name)
    invoice_id = html.escape(invoice.invoice_id)
    total_str = format_money(invoice.subtotal)
    issue_date_str = format_date(invoice.issue_date)
    due_date_str = format_date(invoice.due_date)
    issuer = invoice.issuer

    # Render line items description markdown into HTML
    items_html = []
    for item in invoice.line_items:
        p_name = html.escape(item.product or "Item")
        p_total = format_money(item.total)
        rendered_desc = wrap_money_spans(_md.render(item.description))
        # Keep top-level bullet points flush without deep browser indentation
        rendered_desc = rendered_desc.replace("<ul>", '<ul style="margin: 6px 0 12px 0; padding-left: 16px;">')
        items_html.append(f"""
        <div style="margin-bottom: 24px; padding-bottom: 16px; border-bottom: 1px solid #f1f5f9;">
          <div style="display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 8px;">
            <strong style="font-size: 15px; color: #0f172a;">{p_name}</strong>
            <span style="font-size: 15px; font-weight: 700; color: #0f172a; margin-left: 16px; {MONO_FONT}">{p_total}</span>
          </div>
          <div style="font-size: 14px; color: #334155; line-height: 1.6;">
            {rendered_desc}
          </div>
        </div>
        """)

    line_items_markup = "\n".join(items_html)
    opening_html = ""
    if invoice.opening:
        opening_html = (
            '<p style="margin: 0 0 24px 0; font-size: 15px; line-height: 1.6; color: #334155;">'
            f"{html.escape(invoice.opening)}</p>"
        )
    notes_html = ""
    if invoice.notes:
        note = html.escape(invoice.notes)
        notes_html = (
            '<div style="margin: 0 0 24px; padding: 12px 14px; background-color: #f8fafc; '
            'border: 1px solid #e2e8f0; border-radius: 6px;">'
            '<div style="font-size: 11px; font-weight: 700; letter-spacing: 0.05em; '
            'text-transform: uppercase; color: #64748b; margin-bottom: 4px;">Note</div>'
            f'<div style="font-size: 14px; line-height: 1.5; color: #334155;">{note}</div>'
            "</div>"
        )

    # Stripe Payment Button section
    pay_button_html = ""
    if invoice.pay_url:
        escaped_pay_url = html.escape(invoice.pay_url)
        pay_button_html = f"""
        <div style="margin-top: 24px; text-align: center;">
          <a href="{escaped_pay_url}" style="background-color: #0284c7; color: #ffffff; padding: 14px 32px; font-size: 16px; font-weight: 600; text-decoration: none; border-radius: 6px; display: inline-block; box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);">
            Pay Invoice
          </a>
          <div style="font-size: 12px; color: #64748b; margin-top: 8px;">
            Pay securely with Credit Card or US Bank Transfer (ACH)
          </div>
        </div>
        """
    elif invoice.payment_methods:
        methods = "".join(f"<li>{html.escape(m)}</li>" for m in invoice.payment_methods)
        pay_button_html = f"""
        <div style="margin-top: 16px; font-size: 13px; color: #475569;">
          <strong>Payment instructions:</strong>
          <ul style="margin: 4px 0 0 0; padding-left: 16px;">{methods}</ul>
        </div>
        """

    issuer_name = html.escape(issuer.name) if issuer else "BizKite LLC"
    issuer_address = ""
    if issuer and issuer.address_lines:
        issuer_address = "<br>".join(html.escape(line) for line in issuer.address_lines)

    issuer_contact = []
    if issuer:
        if issuer.email:
            issuer_contact.append(f'<a href="mailto:{html.escape(issuer.email)}" style="color: #0284c7; text-decoration: none;">{html.escape(issuer.email)}</a>')
        if issuer.phone:
            issuer_contact.append(html.escape(issuer.phone))
        if issuer.website:
            issuer_contact.append(f'<a href="{html.escape(issuer.website)}" style="color: #0284c7; text-decoration: none;">{html.escape(issuer.website)}</a>')
    contact_line = " &bull; ".join(issuer_contact)

    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Invoice {invoice_id}</title>
  <style>
    ul {{
      margin: 6px 0 12px 0 !important;
      padding-left: 16px !important;
    }}
  </style>
</head>
<body style="margin: 0; padding: 0; background-color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; -webkit-font-smoothing: antialiased; color: #0f172a;">
  <table width="100%" border="0" cellpadding="0" cellspacing="0" style="background-color: #f8fafc; padding: 32px 16px;">
    <tr>
      <td align="center">
        <!-- Main Card -->
        <table width="100%" border="0" cellpadding="0" cellspacing="0" style="max-width: 600px; background-color: #ffffff; border-radius: 8px; border: 1px solid #e2e8f0; overflow: hidden; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05);">
          
          <!-- Header Banner -->
          <tr>
            <td style="background-color: #0f172a; padding: 20px 32px;">
              <table width="100%" border="0" cellpadding="0" cellspacing="0">
                <tr>
                  <td valign="middle">
                    <img src="cid:bizkite-logo" alt="BizKite" style="height: 36px; width: auto; max-width: 140px; display: block; border: 0; border-radius: 4px; color: #38bdf8; font-size: 20px; font-weight: 700; letter-spacing: -0.02em;" />
                  </td>
                  <td align="right" valign="middle">
                    <span style="color: #94a3b8; font-size: 13px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em;">Invoice #{invoice_id}</span>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Content Body -->
          <tr>
            <td style="padding: 32px;">
              <p style="margin: 0 0 16px 0; font-size: 16px; line-height: 1.5; color: #0f172a;">
                Dear {client_name},
              </p>
              {opening_html}

              {notes_html}

              <!-- QuickBooks-style Highlight Card -->
              <table width="100%" border="0" cellpadding="0" cellspacing="0" style="background-color: #f0f9ff; border: 1px solid #bae6fd; border-radius: 8px; margin-bottom: 32px;">
                <tr>
                  <td style="padding: 24px;">
                    <table width="100%" border="0" cellpadding="0" cellspacing="0">
                      <tr>
                        <td valign="top">
                          <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; font-weight: 700; color: #0369a1;">Amount Due</div>
                          <div style="font-size: 32px; font-weight: 800; color: #0f172a; margin-top: 4px; {MONO_FONT}">{total_str}</div>
                        </td>
                        <td align="right" valign="top">
                          <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; font-weight: 700; color: #0369a1;">Due Date</div>
                          <div style="font-size: 15px; font-weight: 600; color: #0f172a; margin-top: 4px;">{due_date_str}</div>
                          <div style="font-size: 12px; color: #64748b; margin-top: 2px;">Issued {issue_date_str}</div>
                          {f'<div style="font-size: 11px; color: #0369a1; font-weight: 600; margin-top: 2px;">Coverage: {html.escape(invoice.service_period)}</div>' if invoice.service_period else ''}
                          {f'<div style="font-size: 11px; color: #64748b; margin-top: 2px;">Terms: {html.escape(invoice.payment_terms)}</div>' if invoice.payment_terms else ''}
                        </td>
                      </tr>
                    </table>
                    {pay_button_html}
                  </td>
                </tr>
              </table>

              <!-- Section: Details & Work Performed -->
              <div style="margin-bottom: 24px;">
                <h3 style="margin: 0 0 16px 0; font-size: 14px; text-transform: uppercase; letter-spacing: 0.05em; color: #64748b; border-bottom: 2px solid #e2e8f0; padding-bottom: 8px;">
                  Invoice Breakdown
                </h3>
                {line_items_markup}
              </div>

              <!-- Total Summary Line -->
              <table width="100%" border="0" cellpadding="0" cellspacing="0" style="border-top: 2px solid #0f172a; margin-top: 16px; padding-top: 16px;">
                <tr>
                  <td style="font-size: 16px; font-weight: 700; color: #0f172a;">Total Amount Due:</td>
                  <td align="right" style="font-size: 22px; font-weight: 800; color: #0f172a; {MONO_FONT}">{total_str}</td>
                </tr>
              </table>

              <!-- Sign-off -->
              <div style="margin-top: 36px; padding-top: 24px; border-top: 1px solid #e2e8f0;">
                <p style="margin: 0 0 4px 0; font-size: 15px; color: #0f172a; font-weight: 600;">Have a great day!</p>
                <p style="margin: 0; font-size: 14px; color: #334155;">{issuer_name}</p>
                {f'<p style="margin: 4px 0 0 0; font-size: 13px; color: #64748b; line-height: 1.4;">{issuer_address}</p>' if issuer_address else ''}
                {f'<p style="margin: 4px 0 0 0; font-size: 13px; color: #64748b;">{contact_line}</p>' if contact_line else ''}
              </div>

            </td>
          </tr>

          <!-- Footer / Notice -->
          <tr>
            <td style="background-color: #f8fafc; border-top: 1px solid #e2e8f0; padding: 16px 32px; text-align: center;">
              <p style="margin: 0; font-size: 12px; color: #64748b;">
                A PDF copy of this invoice is attached to this email for your records.
              </p>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""
