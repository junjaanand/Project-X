"""Live smoke verification against any running Project X instance (local or production HTTPS).

Verifies:
  1. GET /api/v1/health -> status=ok, db=ok, rls_enforced=True
  2. Fresh owner registration + cookie/token auth + 1-click 3-store Demo Suite seed
  3. Demo Kirana Store: counter checkout bill + UPI payment settlement
  4. Demo Spice Kitchen: open table, add dish, fire KOT, confirm presence in KDS queue
  5. Demo MedPlus Pharmacy: FEFO batch + split-strip Rx checkout + cash settlement

Usage:
  uv run --directory apps/api python ../../scripts/smoke_live.py --base-url http://localhost:3000
  uv run --directory apps/api python ../../scripts/smoke_live.py --base-url https://your-app.vercel.app
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import sys
import urllib.error
import urllib.request
from decimal import Decimal
from uuid import uuid4


class SmokeClient:
    """Minimal stdlib HTTP client supporting cookie persistence and bearer JWT auth."""

    def __init__(self, base_url: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.token: str | None = None
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, object] | None = None,
    ) -> tuple[int, dict[str, object] | list[object]]:
        url = f"{self.base_url}{path}"
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers: dict[str, str] = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                parsed = json.loads(raw) if raw.strip() else {}
                return int(resp.status), parsed
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"{method} {path} failed HTTP {exc.code}: {err_body}") from exc


def _require_dict(val: object, ctx: str) -> dict[str, object]:
    if not isinstance(val, dict):
        raise AssertionError(f"Expected JSON object for {ctx}, got {type(val).__name__}")
    return val


def _require_list(val: object, ctx: str) -> list[object]:
    if not isinstance(val, list):
        raise AssertionError(f"Expected JSON list for {ctx}, got {type(val).__name__}")
    return val


def run_smoke(base_url: str) -> None:
    client = SmokeClient(base_url)

    # 1. Health & RLS enforcement
    status_code, health_raw = client.request("GET", "/api/v1/health")
    health = _require_dict(health_raw, "health")
    if status_code != 200 or health.get("status") != "ok" or health.get("db") != "ok":
        raise AssertionError(f"Unhealthy API response: {health}")
    if health.get("rls_enforced") is not True:
        raise AssertionError(f"Postgres RLS is NOT enforced: {health}")
    print(f"[PASS] 1/5 Health & RLS ok (db_role={health.get('db_role')})")

    # 2. Register user & seed 3-store Demo Suite
    uid = uuid4().hex[:10]
    _, reg_raw = client.request(
        "POST",
        "/api/v1/auth/register",
        {
            "full_name": f"Smoke Owner {uid}",
            "email": f"smoke_{uid}@example.com",
            "password": "SmokePassword123!",
            "device_name": "Smoke Runner",
        },
    )
    reg = _require_dict(reg_raw, "register")
    client.token = str(reg["access_token"])

    _, seed_raw = client.request("POST", "/api/v1/stores/seed-demo-suite")
    seed = _require_dict(seed_raw, "seed-demo-suite")
    client.token = str(seed["access_token"])
    stores_by_preset: dict[str, str] = {}
    for entry_raw in _require_list(seed.get("stores_seeded"), "stores_seeded"):
        entry = _require_dict(entry_raw, "store_summary")
        stores_by_preset[str(entry["preset"])] = str(entry["store_id"])

    for req_preset in ("kirana", "restaurant", "medical"):
        if req_preset not in stores_by_preset:
            raise AssertionError(f"Missing seeded preset '{req_preset}' in {stores_by_preset}")
    print(
        f"[PASS] 2/5 Demo Suite seeded ({len(stores_by_preset)} skins: "
        "kirana, restaurant, medical)"
    )

    # 3. Kirana Counter Checkout + UPI payment
    _, sel_k = client.request(
        "POST", "/api/v1/auth/select-store", {"store_id": stores_by_preset["kirana"]}
    )
    client.token = str(_require_dict(sel_k, "select kirana")["access_token"])
    _, k_prods_raw = client.request("GET", "/api/v1/catalog/products?limit=100")
    k_prods = [_require_dict(p, "product") for p in _require_list(k_prods_raw, "kirana products")]
    kir_item = next((p for p in k_prods if p.get("sku") == "KIR-001"), k_prods[0])

    _, k_order_raw = client.request(
        "POST",
        "/api/v1/orders/checkout",
        {
            "buyer_name": "Smoke Kirana Customer",
            "lines": [{"product_id": kir_item["id"], "qty_sold": "1.0000"}],
        },
    )
    k_order = _require_dict(k_order_raw, "kirana order")
    k_inv_id = k_order.get("invoice_id")
    if not k_inv_id:
        raise AssertionError(f"Kirana checkout returned no invoice_id: {k_order}")
    _, k_paid_raw = client.request(
        "POST",
        f"/api/v1/invoices/{k_inv_id}/payments",
        {
            "payments": [
                {
                    "method": "upi",
                    "amount": str(k_order["grand_total"]),
                    "reference_code": f"SMOKE-KIR-{uid}",
                }
            ]
        },
    )
    k_paid = _require_dict(k_paid_raw, "kirana paid invoice")
    if Decimal(str(k_paid["balance_due"])) != Decimal("0.00"):
        raise AssertionError(f"Kirana invoice unpaid after UPI settlement: {k_paid}")
    print(
        f"[PASS] 3/5 Kirana bill settled ({k_order.get('invoice_number')}, "
        f"INR {k_order.get('grand_total')})"
    )

    # 4. Restaurant Open Table -> Add Line -> Send KOT -> Verify in KDS
    _, sel_r = client.request(
        "POST", "/api/v1/auth/select-store", {"store_id": stores_by_preset["restaurant"]}
    )
    client.token = str(_require_dict(sel_r, "select restaurant")["access_token"])
    _, tables_raw = client.request("GET", "/api/v1/tables")
    tables = [_require_dict(t, "table") for t in _require_list(tables_raw, "tables")]
    avail_table = next((t for t in tables if t.get("status") == "available"), tables[0])

    _, r_open_raw = client.request(
        "POST", f"/api/v1/tables/{avail_table['id']}/open", {"guest_count": 2}
    )
    r_open = _require_dict(r_open_raw, "open table")
    _, r_prods_raw = client.request("GET", "/api/v1/catalog/products?limit=100")
    r_prods = [_require_dict(p, "rst product") for p in _require_list(r_prods_raw, "rst products")]
    rst_item = next((p for p in r_prods if p.get("sku") == "RST-001"), None)
    if rst_item is None:
        rst_item = next(
            (p for p in r_prods if Decimal(str(p.get("selling_price", "0"))) > Decimal("0")),
            None,
        )
    if rst_item is None:
        raise AssertionError(f"No sellable restaurant menu items found in {r_prods}")

    _, r_line_raw = client.request(
        "POST",
        f"/api/v1/orders/{r_open['id']}/lines",
        {
            "expected_version": r_open["version"],
            "product_id": rst_item["id"],
            "qty_sold": "1.0000",
        },
    )
    r_line = _require_dict(r_line_raw, "add dish")
    _, kot_resp_raw = client.request(
        "POST",
        f"/api/v1/orders/{r_line['id']}/kot",
        {"expected_version": r_line["version"], "notes": "Smoke check KOT"},
    )
    kot_resp = _require_dict(kot_resp_raw, "send kot")
    created_kots = _require_list(kot_resp.get("kots"), "created kots")
    if not created_kots:
        raise AssertionError("Restaurant KOT send returned zero tickets.")
    created_kot_id = str(_require_dict(created_kots[0], "kot")["id"])

    _, kds_raw = client.request("GET", "/api/v1/kds/kots")
    kds_ids = {str(_require_dict(k, "kds kot")["id"]) for k in _require_list(kds_raw, "kds queue")}
    if created_kot_id not in kds_ids:
        raise AssertionError(f"KOT {created_kot_id} missing from KDS queue: {kds_ids}")
    print(f"[PASS] 4/5 Restaurant Table {avail_table.get('table_number')} -> KOT queued in KDS")

    # 5. Medical Split-Strip + FEFO Batch Rx Checkout
    _, sel_m = client.request(
        "POST", "/api/v1/auth/select-store", {"store_id": stores_by_preset["medical"]}
    )
    client.token = str(_require_dict(sel_m, "select medical")["access_token"])
    _, m_prods_raw = client.request("GET", "/api/v1/catalog/products?limit=100")
    m_prods = [_require_dict(p, "med product") for p in _require_list(m_prods_raw, "med products")]
    med_item = next((p for p in m_prods if p.get("sku") == "MED-001"), m_prods[0])

    _, units_raw = client.request("GET", "/api/v1/catalog/units")
    units = [_require_dict(u, "unit") for u in _require_list(units_raw, "units")]
    tab_unit = next((u for u in units if u.get("code") == "tab"), None)
    med_line: dict[str, object] = {"product_id": med_item["id"], "qty_sold": "2.0000"}
    if tab_unit is not None:
        med_line["sale_unit_id"] = tab_unit["id"]

    _, m_order_raw = client.request(
        "POST",
        "/api/v1/orders/checkout",
        {
            "buyer_name": "Smoke Patient",
            "metadata": {"doctor_name": "Smoke Prescriber", "patient_name": "Smoke Patient"},
            "lines": [med_line],
        },
    )
    m_order = _require_dict(m_order_raw, "medical order")
    m_lines = _require_list(m_order.get("lines"), "medical lines")
    first_med_line = _require_dict(m_lines[0], "first med line")
    if not first_med_line.get("batch_id"):
        raise AssertionError(
            f"Expected automatic FEFO batch assignment on Rx line: {first_med_line}"
        )
    m_inv_id = m_order["invoice_id"]
    _, m_paid_raw = client.request(
        "POST",
        f"/api/v1/invoices/{m_inv_id}/payments",
        {"payments": [{"method": "cash", "amount": str(m_order["grand_total"])}]},
    )
    m_paid = _require_dict(m_paid_raw, "med paid invoice")
    if Decimal(str(m_paid["balance_due"])) != Decimal("0.00"):
        raise AssertionError(f"Medical Rx invoice unpaid after cash settlement: {m_paid}")
    print(
        f"[PASS] 5/5 Medical FEFO Rx settled ({m_order.get('invoice_number')}, "
        f"batch={first_med_line.get('batch_id')}, INR {m_order.get('grand_total')})"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Live end-to-end smoke check for Project X.")
    parser.add_argument(
        "--base-url",
        default="http://localhost:3000",
        help="Target web proxy or API URL (default: http://localhost:3000)",
    )
    args = parser.parse_args()
    try:
        run_smoke(args.base_url)
    except Exception as exc:
        print(f"[FAIL] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print("ALL LIVE SMOKE CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
