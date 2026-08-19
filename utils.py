"""
Shared helper utilities: access-control decorators, ID generation,
audit logging and GST invoice PDF rendering.
"""
import io
import random
import string
from datetime import datetime
from functools import wraps

from flask import abort, flash, redirect, url_for
from flask_login import current_user

from models import db, AuditLog, Booking, Invoice


# ---------------------------------------------------------------------------
# Access control
# ---------------------------------------------------------------------------
def roles_required(*roles):
    """Restrict a route to the given roles (e.g. 'admin', 'manager')."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return redirect(url_for("login"))
            if current_user.role not in roles:
                flash("You do not have permission to access that page.", "danger")
                return redirect(url_for("dashboard"))
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def store_scoped_query(model_query, store_id_column):
    """Restrict a query to the current user's store unless they are admin."""
    if current_user.is_admin:
        return model_query
    return model_query.filter(store_id_column == current_user.store_id)


def effective_store_id(requested_store_id=None):
    """Admins may switch store context via ?store_id=, everyone else is
    locked to their own store."""
    if current_user.is_admin and requested_store_id:
        return int(requested_store_id)
    return current_user.store_id


# ---------------------------------------------------------------------------
# ID generators
# ---------------------------------------------------------------------------
def generate_tracking_id():
    prefix = "TRK"
    suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
    candidate = f"{prefix}{suffix}"
    while Booking.query.filter_by(tracking_id=candidate).first():
        suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
        candidate = f"{prefix}{suffix}"
    return candidate


def generate_invoice_number(store_id):
    today = datetime.utcnow()
    prefix = f"INV-{store_id}-{today.strftime('%Y%m')}"
    count = Invoice.query.filter(Invoice.invoice_number.like(f"{prefix}%")).count() + 1
    return f"{prefix}-{count:04d}"


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------
def log_action(text, store_id=None):
    entry = AuditLog(
        store_id=store_id or getattr(current_user, "store_id", None),
        user_id=getattr(current_user, "id", None),
        action=text,
    )
    db.session.add(entry)


# ---------------------------------------------------------------------------
# GST Invoice PDF
# ---------------------------------------------------------------------------
def render_invoice_pdf(invoice, customer, store, bookings):
    """Return a BytesIO buffer containing a printable GST invoice PDF."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from reportlab.platypus import (
        SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    )
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=18 * mm, bottomMargin=18 * mm)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("title", parent=styles["Heading1"], fontSize=16)
    normal = styles["Normal"]

    elements = [
        Paragraph(store.store_name or "Courier Franchise", title_style),
        Paragraph(f"{store.address or ''}", normal),
        Paragraph(f"GSTIN: {store.gstin or '-'} | Phone: {store.phone or '-'}", normal),
        Spacer(1, 10),
        Paragraph(f"<b>Tax Invoice: {invoice.invoice_number}</b>", styles["Heading2"]),
        Paragraph(f"Invoice Date: {invoice.invoice_date}", normal),
        Paragraph(
            f"Billing Period: {invoice.period_start} to {invoice.period_end}", normal
        ),
        Spacer(1, 6),
        Paragraph(f"<b>Bill To:</b> {customer.name} ({customer.company_name or '-'})", normal),
        Paragraph(f"Address: {customer.address or '-'}", normal),
        Paragraph(f"Customer GSTIN: {customer.gstin or '-'}", normal),
        Spacer(1, 12),
    ]

    table_data = [["Tracking ID", "Date", "Sender", "Receiver", "Charge (₹)"]]
    for b in bookings:
        table_data.append([
            b.tracking_id, str(b.booking_date), b.sender_name or "-",
            b.receiver_name or "-", f"{b.courier_charge:.2f}"
        ])

    table = Table(table_data, colWidths=[80, 60, 100, 100, 80])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2c3e50")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (4, 0), (4, -1), "RIGHT"),
    ]))
    elements.append(table)
    elements.append(Spacer(1, 14))

    summary_data = [
        ["Taxable Amount", f"₹ {invoice.taxable_amount:.2f}"],
        ["CGST", f"₹ {invoice.cgst:.2f}"],
        ["SGST", f"₹ {invoice.sgst:.2f}"],
        ["IGST", f"₹ {invoice.igst:.2f}"],
        ["Invoice Total", f"₹ {invoice.total_amount:.2f}"],
        ["Previous Outstanding", f"₹ {invoice.previous_outstanding:.2f}"],
        ["Amount Paid", f"₹ {invoice.paid_amount:.2f}"],
        ["Balance Due", f"₹ {invoice.outstanding_amount:.2f}"],
    ]
    summary_table = Table(summary_data, colWidths=[150, 100])
    summary_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
    ]))
    elements.append(summary_table)

    doc.build(elements)
    buf.seek(0)
    return buf
