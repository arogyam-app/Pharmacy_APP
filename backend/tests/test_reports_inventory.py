"""Movement and valuation reports.

The valuation numbers are checked against products worked by hand, because
a quantity times a price is exactly the arithmetic that goes wrong when a
scaled-integer column is multiplied in SQL rather than in Python.
"""

from datetime import timedelta
from uuid import UUID

from app.utils.clock import business_date
from tests.conftest import (
    API,
    make_medicine,
    make_purchase,
    make_supplier,
    sell,
    stocked_medicine,
)

TODAY = business_date()


def fetch(client, headers, path, **params):
    query = {"date_from": TODAY.isoformat(), "date_to": TODAY.isoformat(), **params}
    response = client.get(f"{API}/reports{path}", params=query, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def rows_by(body, key):
    return {row[key]: row for row in body["rows"]}


def a_batch(client, headers, medicine_id, **overrides):
    payload = {
        "medicine_id": medicine_id,
        "batch_no": "B1",
        "expiry_date": (TODAY + timedelta(days=365)).isoformat(),
        "qty_packs": "10",
        "mrp_per_pack": "100.00",
        "gst_rate": "12",
    }
    payload.update(overrides)
    response = client.post(f"{API}/inventory/batches", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


# --- fast moving ---------------------------------------------------------


def test_fast_moving_ranks_by_units_and_reports_cover(client, admin_headers):
    slow, _ = stocked_medicine(client, admin_headers, brand_name="Slowol", qty_packs="10")
    fast, _ = stocked_medicine(client, admin_headers, brand_name="Fastol", qty_packs="10")

    sell(client, admin_headers, [{"medicine_id": fast["id"], "qty_units": "50"}])
    sell(client, admin_headers, [{"medicine_id": slow["id"], "qty_units": "5"}])

    body = fetch(client, admin_headers, "/inventory/fast-moving")

    assert [row["medicine"] for row in body["rows"]] == ["Fastol", "Slowol"]
    top = body["rows"][0]
    assert top["units_sold"] == "50.000"
    assert top["stock_units"] == "50.000"          # 100 units in, 50 out
    assert top["turnover_ratio"] == "1.00"         # sold as much as is left
    assert top["days_of_cover"] == 1               # a one-day window, 50/day
    assert body["totals"]["units_sold"] == "55.000"


def test_fast_moving_honours_the_top_limit(client, admin_headers):
    for index in range(3):
        medicine, _ = stocked_medicine(client, admin_headers, brand_name=f"Topol {index}")
        sell(client, admin_headers, [{"medicine_id": medicine["id"], "qty_units": str(index + 1)}])

    body = fetch(client, admin_headers, "/inventory/fast-moving", top=2)

    assert len(body["rows"]) == 2
    assert body["meta"]["top"] == 2


def test_a_medicine_that_never_sold_is_absent_from_fast_moving(client, admin_headers):
    stocked_medicine(client, admin_headers, brand_name="Neverol")

    assert fetch(client, admin_headers, "/inventory/fast-moving")["rows"] == []


# --- slow moving ---------------------------------------------------------


def test_slow_moving_lists_stock_that_did_not_move_with_its_locked_value(
    client, admin_headers
):
    supplier = make_supplier(client, admin_headers)
    idle = make_medicine(client, admin_headers, brand_name="Idlol")
    moving = make_medicine(client, admin_headers, brand_name="Movol")
    # 10 packs of 10 at ₹100 cost, ₹150 MRP -> 100 units at ₹10 / ₹15.
    make_purchase(client, admin_headers, supplier["id"], idle["id"])
    make_purchase(
        client, admin_headers, supplier["id"], moving["id"],
        supplier_invoice_no="SUP-002",
    )
    sell(client, admin_headers, [{"medicine_id": moving["id"], "qty_units": "5"}])

    body = fetch(client, admin_headers, "/inventory/slow-moving")

    assert [row["medicine"] for row in body["rows"]] == ["Idlol"]
    row = body["rows"][0]
    assert row["units_sold"] == "0.000"
    assert row["stock_units"] == "100.000"
    assert row["cost_value"] == "1000.00"
    assert row["mrp_value"] == "1500.00"
    assert row["last_sold"] == ""
    assert body["meta"]["threshold_units"] == "0.000"


def test_the_threshold_widens_what_counts_as_slow(client, admin_headers):
    medicine, _ = stocked_medicine(client, admin_headers, brand_name="Trickleol")
    sell(client, admin_headers, [{"medicine_id": medicine["id"], "qty_units": "3"}])

    assert fetch(client, admin_headers, "/inventory/slow-moving")["rows"] == []

    body = fetch(client, admin_headers, "/inventory/slow-moving", threshold_units="5")
    assert body["rows"][0]["medicine"] == "Trickleol"
    assert body["rows"][0]["units_sold"] == "3.000"
    assert body["rows"][0]["last_sold"] == TODAY.isoformat()
    assert body["rows"][0]["days_since_sale"] == 0


def test_a_medicine_with_no_stock_is_not_a_slow_mover(client, admin_headers):
    medicine, _ = stocked_medicine(client, admin_headers, brand_name="Soldoutol", qty_packs="1")
    sell(client, admin_headers, [{"medicine_id": medicine["id"], "qty_units": "10"}])

    body = fetch(client, admin_headers, "/inventory/slow-moving", threshold_units="100")
    assert body["rows"] == []


# --- valuation -----------------------------------------------------------


def test_valuation_multiplies_units_by_cost_and_by_mrp(client, admin_headers):
    supplier = make_supplier(client, admin_headers)
    medicine = make_medicine(client, admin_headers, brand_name="Valuol")
    make_purchase(client, admin_headers, supplier["id"], medicine["id"])

    body = fetch(client, admin_headers, "/inventory/valuation")

    assert len(body["rows"]) == 1
    row = body["rows"][0]
    assert row["medicine"] == "Valuol"
    assert row["stock_units"] == "100.000"
    assert row["unit_cost"] == "10.00"
    assert row["cost_value"] == "1000.00"
    assert row["unit_mrp"] == "15.00"
    assert row["mrp_value"] == "1500.00"
    assert row["margin_value"] == "500.00"
    assert row["margin_pct"] == "33.33"
    assert body["totals"]["cost_value"] == "1000.00"
    assert body["meta"]["as_at"] == TODAY.isoformat()


def test_opening_stock_has_no_cost_and_is_counted_as_such(client, admin_headers):
    medicine, _ = stocked_medicine(client, admin_headers, brand_name="Openingol")

    body = fetch(client, admin_headers, "/inventory/valuation")

    assert body["rows"][0]["unit_cost"] == ""
    assert body["rows"][0]["cost_value"] == "0.00"
    assert body["meta"]["batches_without_cost"] == 1


def test_an_empty_batch_leaves_the_valuation(client, admin_headers):
    medicine, _ = stocked_medicine(client, admin_headers, brand_name="Emptyol", qty_packs="1")
    sell(client, admin_headers, [{"medicine_id": medicine["id"], "qty_units": "10"}])

    assert fetch(client, admin_headers, "/inventory/valuation")["rows"] == []


def test_item_value_separates_types_paginates_and_sorts(client, admin_headers):
    from tests.test_general_items import make_general

    supplier = make_supplier(client, admin_headers)
    first = make_medicine(client, admin_headers, brand_name="Zedol")
    second = make_medicine(client, admin_headers, brand_name="Apol")
    general = make_general(client, admin_headers, brand_name="Soap")
    make_purchase(
        client, admin_headers, supplier["id"], first["id"],
        supplier_invoice_no="INV-1",
    )
    make_purchase(
        client, admin_headers, supplier["id"], second["id"],
        supplier_invoice_no="INV-2",
    )
    make_purchase(
        client, admin_headers, supplier["id"], general["id"],
        supplier_invoice_no="INV-3",
    )

    url = f"{API}/reports/inventory/item-value"
    page = client.get(
        url,
        params={"item_type": "MEDICINE", "page": 1, "page_size": 1},
        headers=admin_headers,
    )
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["total"] == 2
    assert body["total_value"] == "2000.00"
    assert body["rows"][0]["item_name"] == "Apol"
    assert body["rows"][0]["mrp_per_pack"] == "150.00"
    assert body["rows"][0]["expiry_date"]
    assert len(body["rows"]) == 1

    reverse = client.get(
        url,
        params={"item_type": "MEDICINE", "sort": "name_desc"},
        headers=admin_headers,
    ).json()
    assert reverse["rows"][0]["item_name"] == "Zedol"

    searched = client.get(
        url,
        params={"item_type": "MEDICINE", "q": "apol"},
        headers=admin_headers,
    ).json()
    assert searched["total"] == 1
    assert searched["rows"][0]["item_name"] == "Apol"

    general_body = client.get(
        url, params={"item_type": "GENERAL"}, headers=admin_headers
    ).json()
    assert general_body["total"] == 1
    assert general_body["rows"][0]["item_name"] == "Soap"


def test_item_value_edit_updates_catalogue_cost_mrp_and_stock_ledger(
    client, admin_headers, db
):
    supplier = make_supplier(client, admin_headers)
    medicine = make_medicine(client, admin_headers, brand_name="Editol")
    make_purchase(client, admin_headers, supplier["id"], medicine["id"])
    value_url = f"{API}/reports/inventory/item-value"
    row = client.get(
        value_url, params={"item_type": "MEDICINE"}, headers=admin_headers
    ).json()["rows"][0]

    response = client.patch(
        f"{API}/inventory/batches/{row['batch_id']}/value",
        json={
            "brand_name": "Renamed Editol",
            "pack_label": "10 tablet pack",
            "qty_available_units": "80",
            "mrp_per_pack": "140.00",
            "reason": "Physical stock recount",
        },
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text

    result = client.get(
        value_url,
        params={"item_type": "MEDICINE", "q": "Renamed Editol"},
        headers=admin_headers,
    ).json()
    updated = result["rows"][0]
    assert updated["item_name"] == "Renamed Editol"
    assert updated["pack"] == "10 tablet pack"
    assert updated["stock_units"] == "80.000"
    assert updated["cost_value"] == "800.00"
    assert updated["mrp_per_pack"] == "140.00"

    cost_edit = client.patch(
        f"{API}/inventory/batches/{row['batch_id']}/value",
        json={"cost_value": "640.00"},
        headers=admin_headers,
    )
    assert cost_edit.status_code == 200, cost_edit.text
    updated = client.get(
        value_url,
        params={"item_type": "MEDICINE", "q": "Renamed Editol"},
        headers=admin_headers,
    ).json()["rows"][0]
    assert updated["cost_value"] == "640.00"

    from app.models.inventory import StockLedger

    adjustment = (
        db.query(StockLedger)
        .filter(
            StockLedger.batch_id == UUID(row["batch_id"]),
            StockLedger.movement_type == "ADJUSTMENT_OUT",
            StockLedger.reason == "Physical stock recount",
        )
        .one()
    )
    assert adjustment.movement_type == "ADJUSTMENT_OUT"
    assert adjustment.qty_units_delta == -20
    assert adjustment.reason == "Physical stock recount"


def test_inventory_value_invoice_attribution_can_move_to_another_supplier(
    client, admin_headers, db
):
    from app.models.purchase import PurchaseInvoice

    original_supplier = make_supplier(client, admin_headers, name="Original Distributor")
    corrected_supplier = make_supplier(client, admin_headers, name="Correct Distributor")
    item = make_medicine(client, admin_headers, brand_name="Invoicefixol")
    other_item = make_medicine(client, admin_headers, brand_name="Otherol")
    original_invoice = make_purchase(
        client,
        admin_headers,
        original_supplier["id"],
        item["id"],
        supplier_invoice_no="WRONG-REF",
    )
    corrected_invoice = make_purchase(
        client,
        admin_headers,
        corrected_supplier["id"],
        other_item["id"],
        supplier_invoice_no="RIGHT-REF",
    )

    endpoint = f"{API}/reports/inventory/item-value"
    row = client.get(
        endpoint, params={"item_type": "MEDICINE", "q": "Invoicefixol"},
        headers=admin_headers,
    ).json()["rows"][0]
    assert row["supplier_name"] == "Original Distributor"
    assert row["supplier_invoice_no"] == "WRONG-REF"

    options = client.get(
        f"{API}/reports/inventory/purchase-invoices",
        params={"q": "Correct Distributor"},
        headers=admin_headers,
    )
    assert options.status_code == 200
    assert any(option["id"] == corrected_invoice["id"] for option in options.json())

    updated = client.patch(
        f"{API}/inventory/batches/{row['batch_id']}/value",
        json={"assigned_purchase_invoice_id": corrected_invoice["id"]},
        headers=admin_headers,
    )
    assert updated.status_code == 200, updated.text

    row_after = client.get(
        endpoint, params={"item_type": "MEDICINE", "q": "Invoicefixol"},
        headers=admin_headers,
    ).json()["rows"][0]
    assert row_after["supplier_name"] == "Correct Distributor"
    assert row_after["supplier_invoice_no"] == "RIGHT-REF"

    supplier_filtered = client.get(
        endpoint,
        params={
            "item_type": "MEDICINE",
            "q": "Invoicefixol",
            "supplier_id": corrected_supplier["id"],
        },
        headers=admin_headers,
    ).json()
    assert supplier_filtered["total"] == 1
    assert supplier_filtered["rows"][0]["batch_id"] == row["batch_id"]

    invoice_filtered = client.get(
        endpoint,
        params={
            "item_type": "MEDICINE",
            "q": "Invoicefixol",
            "invoice_id": corrected_invoice["id"],
        },
        headers=admin_headers,
    ).json()
    assert invoice_filtered["total"] == 1

    export = client.get(
        endpoint,
        params={
            "item_type": "MEDICINE",
            "q": "Invoicefixol",
            "supplier_id": corrected_supplier["id"],
            "format": "xlsx",
        },
        headers=admin_headers,
    )
    assert export.status_code == 200
    from io import BytesIO
    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(export.content), read_only=True, data_only=True)
    assert workbook.active.max_row == 6
    assert workbook.active.cell(row=5, column=1).value == "Invoicefixol"
    workbook.close()

    unchanged_source = db.get(PurchaseInvoice, UUID(original_invoice["id"]))
    unchanged_target = db.get(PurchaseInvoice, UUID(corrected_invoice["id"]))
    assert unchanged_source.supplier_invoice_no == "WRONG-REF"
    assert unchanged_source.supplier_id == UUID(original_supplier["id"])
    assert unchanged_target.supplier_invoice_no == "RIGHT-REF"
    assert unchanged_target.supplier_id == UUID(corrected_supplier["id"])


def test_item_value_excel_download_contains_complete_category(client, admin_headers):
    supplier = make_supplier(client, admin_headers)
    first = make_medicine(client, admin_headers, brand_name="Excelol", pack_size="1")
    second = make_medicine(client, admin_headers, brand_name="Sheetol", pack_size="1")
    make_purchase(
        client, admin_headers, supplier["id"], first["id"], supplier_invoice_no="XLS-1"
    )
    make_purchase(
        client, admin_headers, supplier["id"], second["id"], supplier_invoice_no="XLS-2"
    )
    response = client.get(
        f"{API}/reports/inventory/item-value",
        params={"item_type": "MEDICINE", "page_size": 1, "format": "xlsx"},
        headers=admin_headers,
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert response.content.startswith(b"PK")
    from io import BytesIO
    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(response.content), read_only=True, data_only=True)
    sheet = workbook.active
    assert sheet.max_row == 7
    assert {sheet.cell(row=row, column=1).value for row in (5, 6)} == {"Excelol", "Sheetol"}
    workbook.close()


# --- expiry ageing -------------------------------------------------------


def test_expiry_ageing_puts_each_batch_in_its_bucket(client, admin_headers):
    near = make_medicine(client, admin_headers, brand_name="Nearol")
    far = make_medicine(client, admin_headers, brand_name="Farol")
    a_batch(client, admin_headers, near["id"], expiry_date=(TODAY + timedelta(days=20)).isoformat())
    a_batch(
        client, admin_headers, far["id"], batch_no="B2",
        expiry_date=(TODAY + timedelta(days=200)).isoformat(),
    )

    body = fetch(client, admin_headers, "/inventory/expiry-ageing")
    buckets = rows_by(body, "bucket")

    # Every bucket is present, even the empty ones — the five time windows,
    # "Expired", and the one for stock with no shelf life at all.
    assert len(body["rows"]) == 7
    assert buckets["Within 30 days"]["batch_count"] == 1
    assert buckets["Within 30 days"]["stock_units"] == "100.000"
    assert buckets["Within 30 days"]["mrp_value"] == "1000.00"
    assert buckets["Beyond 180 days"]["batch_count"] == 1
    assert buckets["31 - 60 days"]["batch_count"] == 0
    assert buckets["Within 30 days"]["share_pct"] == "50.00"
    assert body["totals"]["mrp_value"] == "2000.00"
    assert body["totals"]["share_pct"] == "100.00"


def test_an_expired_batch_lands_in_the_expired_bucket(client, admin_headers, db):
    medicine, batch = stocked_medicine(client, admin_headers, brand_name="Goneol")

    from app.models.inventory import Batch

    row = db.query(Batch).filter(Batch.id == batch["id"]).one()
    row.expiry_date = TODAY - timedelta(days=1)
    db.commit()

    buckets = rows_by(fetch(client, admin_headers, "/inventory/expiry-ageing"), "bucket")
    assert buckets["Expired"]["batch_count"] == 1
    assert buckets["Expired"]["medicine_count"] == 1


def test_ageing_of_an_empty_shelf_is_all_zeroes(client, admin_headers):
    body = fetch(client, admin_headers, "/inventory/expiry-ageing")

    assert len(body["rows"]) == 7
    assert all(row["batch_count"] == 0 for row in body["rows"])
    assert body["totals"]["share_pct"] == "0.00"


# --- access --------------------------------------------------------------


def test_a_sales_executive_cannot_read_stock_valuation(client, sales_headers):
    response = client.get(f"{API}/reports/inventory/valuation", headers=sales_headers)
    assert response.status_code == 403
    item_value = client.get(
        f"{API}/reports/inventory/item-value",
        params={"item_type": "MEDICINE"},
        headers=sales_headers,
    )
    assert item_value.status_code == 403
    edit = client.patch(
        f"{API}/inventory/batches/{UUID(int=1)}/value",
        json={"brand_name": "No access"},
        headers=sales_headers,
    )
    assert edit.status_code == 403
