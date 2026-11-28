"""Reports — admin only, date-ranged, and downloadable.

Every route here is the same three lines: build a `ReportTable` in the
service layer, hand it to `render`, done. `?format=` is implemented once, so
a report added next month is a service function and one route, and it can be
exported to CSV and XLSX without anybody writing an exporter.

Cost, margin and supplier prices run through these reports, which is why the
whole router is behind `AdminUser` — a sales executive gets a 403 from the
route, not a hidden menu item (CLAUDE.md rule 4).
"""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import or_

from app.core.deps import AdminUser, DbSession
from app.models.enums import ItemType
from app.models.party import Supplier
from app.models.purchase import PurchaseInvoice
from app.schemas.report import ReportFormat, ReportOut, ReportRange
from app.services.reports import NUMERIC_TYPES, ReportTable
from app.services.reports import business, gst
from app.services.reports import inventory as inventory_reports
from app.services.reports import sales as sales_reports
from app.utils.csv_export import csv_response
from app.utils.spreadsheet import xlsx_response, xlsx_table

router = APIRouter()


def render(table: ReportTable, date_range, fmt: ReportFormat):
    """One report, as JSON, a CSV download or a spreadsheet."""
    if fmt == "csv":
        return csv_response(
            filename=f"{date_range.slug(table.key.replace('_', '-'))}.csv",
            header=[column.label for column in table.columns],
            rows=_csv_rows(table),
        )

    if fmt == "xlsx":
        content = xlsx_table(
            [(c.key, c.label, c.type) for c in table.columns],
            table.rows,
            title=table.title,
            subtitle=date_range.label,
            totals=table.totals,
            numeric_types=NUMERIC_TYPES,
        )
        return xlsx_response(content, f"{date_range.slug(table.key.replace('_', '-'))}.xlsx")

    return ReportOut(
        report=table.key,
        title=table.title,
        date_from=date_range.date_from,
        date_to=date_range.date_to,
        generated_at=datetime.now(timezone.utc).isoformat(),
        columns=[{"key": c.key, "label": c.label, "type": c.type} for c in table.columns],
        rows=table.rows,
        totals=table.totals,
        meta=table.meta,
    )


def _csv_rows(table: ReportTable):
    for row in table.rows:
        yield [row.get(column.key) for column in table.columns]
    if table.totals:
        # Same trick as the spreadsheet: label the row if the report's first
        # column has nothing to say about a total.
        totals = dict(table.totals)
        first = table.columns[0].key
        totals.setdefault(first, "Total")
        yield [totals.get(column.key) for column in table.columns]


FormatQuery = Query("json", description="json | csv | xlsx")


# --- GST -----------------------------------------------------------------


@router.get("/gst/outward-summary", response_model=None)
def gst_outward_summary(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    format: ReportFormat = FormatQuery,
):
    """Rate-wise outward supply, B2C vs B2B, net of the period's credit notes."""
    table = gst.outward_summary(db, user.store_id, date_range.date_from, date_range.date_to)
    return render(table, date_range, format)


@router.get("/gst/inward-summary", response_model=None)
def gst_inward_summary(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    format: ReportFormat = FormatQuery,
):
    """The purchase register: supplier and rate-wise input tax."""
    table = gst.inward_summary(db, user.store_id, date_range.date_from, date_range.date_to)
    return render(table, date_range, format)


@router.get("/gst/net-liability", response_model=None)
def gst_net_liability(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    format: ReportFormat = FormatQuery,
):
    """Outward tax less input credit, per rate, per month."""
    table = gst.net_liability(db, user.store_id, date_range.date_from, date_range.date_to)
    return render(table, date_range, format)


# --- sales ---------------------------------------------------------------


@router.get("/sales/daybook", response_model=None)
def sales_daybook(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    format: ReportFormat = FormatQuery,
):
    """Invoice-wise takings, with the payment-mode split for the drawer."""
    table = sales_reports.daybook(db, user.store_id, date_range.date_from, date_range.date_to)
    return render(table, date_range, format)


@router.get("/sales/by-executive", response_model=None)
def sales_by_executive(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    format: ReportFormat = FormatQuery,
):
    """Volume, discounting and the void/return rate for each executive."""
    table = sales_reports.by_executive(db, user.store_id, date_range.date_from, date_range.date_to)
    return render(table, date_range, format)


# --- inventory -----------------------------------------------------------


@router.get("/inventory/fast-moving", response_model=None)
def inventory_fast_moving(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    top: int = Query(50, ge=1, le=500),
    format: ReportFormat = FormatQuery,
):
    """The best sellers of the window, with turnover and days of cover."""
    table = inventory_reports.fast_moving(
        db, user.store_id, date_range.date_from, date_range.date_to, top=top
    )
    return render(table, date_range, format)


@router.get("/inventory/slow-moving", response_model=None)
def inventory_slow_moving(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    threshold_units: Decimal | None = Query(None, ge=0),
    format: ReportFormat = FormatQuery,
):
    """Stock that did not move past the threshold, and the money inside it."""
    table = inventory_reports.slow_moving(
        db, user.store_id, date_range.date_from, date_range.date_to,
        threshold_units=threshold_units,
    )
    return render(table, date_range, format)


@router.get("/inventory/valuation", response_model=None)
def inventory_valuation(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    format: ReportFormat = FormatQuery,
):
    """Batch-wise stock at cost and at MRP. As at today — see `meta.as_at`."""
    return render(inventory_reports.valuation(db, user.store_id), date_range, format)


@router.get("/inventory/item-value", response_model=None)
def inventory_item_value(
    user: AdminUser,
    db: DbSession,
    item_type: ItemType,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    sort: Literal["name_asc", "name_desc"] = "name_asc",
    q: str | None = Query(None, max_length=200),
    supplier_id: UUID | None = None,
    invoice_id: UUID | None = None,
    format: ReportFormat = FormatQuery,
):
    """Per-batch current inventory value at purchase cost, medicine or general."""
    table = inventory_reports.item_value(
        db,
        user.store_id,
        item_type,
        sort,
        q=q,
        supplier_id=supplier_id,
        invoice_id=invoice_id,
    )
    if format == "xlsx":
        content = xlsx_table(
            [(column.key, column.label, column.type) for column in table.columns],
            table.rows,
            title=table.title,
            subtitle=f"Stock as at {table.meta['as_at']}",
            totals=table.totals,
            numeric_types=NUMERIC_TYPES,
        )
        filename = f"{item_type.value.lower()}-inventory-value-{table.meta['as_at']}.xlsx"
        return xlsx_response(content, filename)
    if format == "csv":
        def rows():
            for row in table.rows:
                yield [row.get(column.key) for column in table.columns]
            totals = dict(table.totals or {})
            totals.setdefault(table.columns[0].key, "Total")
            yield [totals.get(column.key) for column in table.columns]

        filename = f"{item_type.value.lower()}-inventory-value-{table.meta['as_at']}.csv"
        return csv_response(
            filename=filename,
            header=[column.label for column in table.columns],
            rows=rows(),
        )

    count = len(table.rows)
    start = (page - 1) * page_size
    return {
        "title": table.title,
        "item_type": item_type.value,
        "as_at": table.meta["as_at"],
        "page": page,
        "page_size": page_size,
        "total": count,
        "batch_count": table.meta["batch_count"],
        "total_value": table.totals["cost_value"],
        "supplier_options": table.meta["supplier_options"],
        "invoice_options": table.meta["invoice_options"],
        "rows": table.rows[start : start + page_size],
    }


@router.get("/inventory/purchase-invoices", response_model=None)
def inventory_purchase_invoice_options(
    user: AdminUser,
    db: DbSession,
    q: str | None = Query(None, max_length=200),
    selected_id: UUID | None = None,
    limit: int = Query(50, ge=1, le=100),
):
    """Search active store invoices for inventory attribution corrections."""
    query = (
        db.query(
            PurchaseInvoice.id,
            PurchaseInvoice.supplier_invoice_no,
            PurchaseInvoice.doc_number,
            Supplier.name.label("supplier_name"),
        )
        .join(Supplier, PurchaseInvoice.supplier_id == Supplier.id)
        .filter(
            PurchaseInvoice.store_id == user.store_id,
            PurchaseInvoice.is_cancelled.is_(False),
        )
    )
    if q and q.strip():
        needle = f"%{q.strip()}%"
        query = query.filter(
            or_(
                PurchaseInvoice.supplier_invoice_no.ilike(needle),
                PurchaseInvoice.doc_number.ilike(needle),
                Supplier.name.ilike(needle),
            )
        )
    rows = (
        query.order_by(PurchaseInvoice.received_date.desc(), PurchaseInvoice.id.desc())
        .limit(limit)
        .all()
    )
    if selected_id is not None and all(row.id != selected_id for row in rows):
        selected = (
            db.query(
                PurchaseInvoice.id,
                PurchaseInvoice.supplier_invoice_no,
                PurchaseInvoice.doc_number,
                Supplier.name.label("supplier_name"),
            )
            .join(Supplier, PurchaseInvoice.supplier_id == Supplier.id)
            .filter(
                PurchaseInvoice.id == selected_id,
                PurchaseInvoice.store_id == user.store_id,
                PurchaseInvoice.is_cancelled.is_(False),
            )
            .first()
        )
        if selected is not None:
            rows.append(selected)
    return [
        {
            "id": str(row.id),
            "supplier_invoice_no": row.supplier_invoice_no,
            "doc_number": row.doc_number,
            "supplier_name": row.supplier_name,
        }
        for row in rows
    ]


@router.get("/inventory/expiry-ageing", response_model=None)
def inventory_expiry_ageing(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    format: ReportFormat = FormatQuery,
):
    """Expired / 30 / 60 / 90 / 180-day buckets, by value. As at today."""
    return render(inventory_reports.expiry_ageing(db, user.store_id), date_range, format)


# --- margin, people, credit and the paper trail --------------------------


@router.get("/profitability", response_model=None)
def profitability(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    group_by: Literal["medicine", "manufacturer", "month"] = "medicine",
    format: ReportFormat = FormatQuery,
):
    """Revenue (ex-GST) less cost of goods sold, net of returns."""
    table = business.profitability(
        db, user.store_id, date_range.date_from, date_range.date_to, group_by=group_by
    )
    return render(table, date_range, format)


@router.get("/customers/top", response_model=None)
def customers_top(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    top: int = Query(50, ge=1, le=500),
    format: ReportFormat = FormatQuery,
):
    """Customers ranked by what they were billed."""
    table = business.top_customers(
        db, user.store_id, date_range.date_from, date_range.date_to, top=top
    )
    return render(table, date_range, format)


@router.get("/doctors/top", response_model=None)
def doctors_top(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    top: int = Query(50, ge=1, le=500),
    format: ReportFormat = FormatQuery,
):
    """Prescribers ranked by the value they sent to the counter."""
    table = business.top_doctors(
        db, user.store_id, date_range.date_from, date_range.date_to, top=top
    )
    return render(table, date_range, format)


@router.get("/credit-notes/ledger", response_model=None)
def credit_notes_ledger(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    format: ReportFormat = FormatQuery,
):
    """Notes issued in the window: redeemed, outstanding and expiring."""
    table = business.credit_note_ledger(
        db, user.store_id, date_range.date_from, date_range.date_to
    )
    return render(table, date_range, format)


@router.get("/audit", response_model=None)
def audit(
    user: AdminUser,
    db: DbSession,
    date_range: ReportRange,
    format: ReportFormat = FormatQuery,
):
    """Voids, approvals, rejections and discount overrides."""
    table = business.audit_report(db, user.store_id, date_range.date_from, date_range.date_to)
    return render(table, date_range, format)
