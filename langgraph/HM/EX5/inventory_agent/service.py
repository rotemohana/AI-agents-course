"""Deterministic inventory calculations backed only by narrow Supabase RPCs."""
from __future__ import annotations

import os
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlsplit

ZERO = Decimal(0)


def dec(value: Any) -> Decimal:
    value = Decimal(str(value))
    if not value.is_finite():
        raise ValueError("Values must be finite")
    return value


def money(value: Any) -> str:
    return str(dec(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def positive_int(value: Any, label: str = "quantity") -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


def rounded_pack(value: Any, pack: int, moq: int) -> int:
    positive_int(pack, "pack"); positive_int(moq, "MOQ")
    return int((max(dec(value), dec(moq)) / pack).to_integral_value(rounding=ROUND_CEILING)) * pack


def unit_price(option: dict, quantity: int) -> Decimal:
    price = dec(option["unit_price"])
    for br in sorted(option.get("price_breaks", []), key=lambda x: x["min_quantity"]):
        if quantity >= br["min_quantity"]:
            price = dec(br["unit_price"])
    return price


def basket_cost(lines: list[dict]) -> dict:
    if not lines:
        raise ValueError("Basket must contain at least one line")
    first = lines[0]["option"]
    supplier = first["supplier"]
    seen = set(); merchandise = ZERO; details = []
    for line in lines:
        sku = line["sku"]; option = line["option"]; qty = positive_int(line["quantity"])
        if sku in seen or option["supplier"] != supplier:
            raise ValueError("Lines must have unique SKUs and one supplier")
        seen.add(sku)
        if qty < option["moq"] or qty % option["pack_size"]:
            raise ValueError("Quantity violates MOQ or pack size")
        price = unit_price(option, qty); merchandise += price * qty
        details.append({"sku": sku, "quantity": qty, "unit_price": money(price)})
    if merchandise < dec(first["minimum_order"]):
        raise ValueError("Supplier minimum order not met")
    fee = dec(first["order_fee"])
    shipping = dec(first["shipping_fee"]) if merchandise < dec(first["free_shipping_threshold"]) else ZERO
    return {"supplier": supplier, "lines": details, "merchandise": money(merchandise),
            "order_fee": money(fee), "shipping": money(shipping), "total": money(merchandise + fee + shipping)}


def eoq_quantity(annual_demand: Any, order_cost: Any, holding_cost: Any) -> Decimal:
    d, s, h = map(dec, (annual_demand, order_cost, holding_cost))
    if min(d, s, h) < 0:
        raise ValueError("EOQ inputs cannot be negative")
    if d == 0:
        return ZERO
    if h == 0:
        raise ValueError("Holding cost must be positive when demand is positive")
    return (2 * d * s / h).sqrt()


def candidate_quantities(annual: Decimal, rate: Decimal, option: dict, limit: int) -> list[int]:
    """EOQ, discount, shipping and minimum boundary candidates under a trusted cap."""
    pack, moq = option["pack_size"], option["moq"]
    candidates = {rounded_pack(moq, pack, moq)}
    prices = [dec(option["unit_price"])] + [dec(b["unit_price"]) for b in option.get("price_breaks", [])]
    for price in prices:
        if price * rate > 0:
            raw = eoq_quantity(annual, option["order_fee"], price * rate)
            candidates.add(rounded_pack(raw, pack, moq))
            down = int((raw / pack).to_integral_value(rounding=ROUND_FLOOR)) * pack
            if down >= moq: candidates.add(down)
        if price > 0:
            for threshold in (option["free_shipping_threshold"], option["minimum_order"]):
                candidates.add(rounded_pack(dec(threshold) / price, pack, moq))
    for br in option.get("price_breaks", []):
        candidates.add(rounded_pack(br["min_quantity"], pack, moq))
    cap_quantity = limit // pack * pack
    if cap_quantity >= moq: candidates.add(cap_quantity)
    return sorted(q for q in candidates if q <= limit)


class InventoryService:
    def __init__(self, client: Any):
        self._client = client

    @classmethod
    def from_environment(cls) -> "InventoryService":
        from dotenv import load_dotenv
        from supabase import create_client
        load_dotenv()
        url, key = os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY")
        if not url or not key:
            try:
                from google.colab import userdata
                url = url or userdata.get("SUPABASE_URL")
                key = key or userdata.get("SUPABASE_KEY")
            except (ImportError, KeyError):
                pass
        if not url or not key: raise ValueError("SUPABASE_URL and SUPABASE_KEY are required")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ValueError("SUPABASE_URL must be an HTTPS project API origin")
        return cls(create_client(url, key))

    def _rpc(self, name: str, args: dict | None = None) -> Any:
        return self._client.rpc(name, args or {}).execute().data

    def list_inventory(self) -> dict:
        status = dict(self._rpc("inventory_status"))
        status["orders"] = self._rpc("inventory_orders")
        return status

    def get_sales_history(self, sku: str) -> list[dict]:
        return self._rpc("inventory_sales_history", {"requested_sku": sku, "days_back": 90})

    def get_supplier_options(self, sku: str) -> list[dict]:
        return self._rpc("inventory_supplier_options", {"requested_sku": sku})

    def get_supplier_messages(self) -> list[dict]:
        return self._rpc("inventory_messages")

    def estimate_demand(self, sku: str, exclude_sales_ids: list[int] | None = None) -> dict:
        rows = self.get_sales_history(sku); excluded = exclude_sales_ids or []
        today = date.fromisoformat(self.list_inventory()["simulated_date"])
        if any(not today - timedelta(days=90) <= date.fromisoformat(r["sale_date"]) < today for r in rows):
            raise ValueError("Sales history contains a date outside the requested window")
        if len({r["id"] for r in rows}) != len(rows) or len({r["sale_date"] for r in rows}) != len(rows):
            raise ValueError("Sales history contains duplicate IDs or dates")
        if any(isinstance(i, bool) or not isinstance(i, int) or i <= 0 for i in excluded) or len(set(excluded)) != len(excluded):
            raise ValueError("Exclusions must be unique positive sales IDs")
        allowed = {r["id"] for r in rows if r.get("annotation")}
        if not set(excluded) <= allowed: raise ValueError("Only annotated in-window sales for this SKU may be excluded")
        total = sum((dec(r["quantity"]) for r in rows if r["id"] not in excluded), ZERO)
        daily = total / Decimal(90)
        return {"sku": sku, "daily": str(daily), "annual": str(daily * 365), "excluded_sales_ids": excluded,
                "note": "Excluding a daily aggregate also removes its ordinary sales; denominator remains 90."}

    def calculate_eoq(self, annual_demand: str | None = None, order_cost: str | None = None,
                      holding_cost: str | None = None, sku: str | None = None,
                      supplier: str | None = None, exclude_sales_ids: list[int] | None = None) -> dict:
        if sku is not None or supplier is not None:
            if not sku or not supplier or any(x is not None for x in (annual_demand, order_cost, holding_cost)):
                raise ValueError("Provide either SKU and supplier or the three direct EOQ inputs")
            product = self._product(self.list_inventory(), sku)
            offer = next((o for o in self.get_supplier_options(sku) if o['supplier'] == supplier), None)
            if offer is None: raise ValueError("Supplier does not offer SKU")
            demand = self.estimate_demand(sku, exclude_sales_ids)
            annual = dec(demand['annual']); setup = dec(offer['order_fee'])
            holding = dec(offer['unit_price']) * dec(product['annual_holding_rate'])
            return {'sku':sku, 'supplier':supplier, 'eoq':str(eoq_quantity(annual,setup,holding)),
                    'annual_demand':str(annual), 'order_cost':money(setup), 'holding_cost':str(holding),
                    'unit_price':money(offer['unit_price']), 'excluded_sales_ids':exclude_sales_ids or [],
                    'note':'Uses master base price; the planner separately evaluates all-unit discount candidates.'}
        if exclude_sales_ids or any(x is None for x in (annual_demand,order_cost,holding_cost)):
            raise ValueError("Supply annual demand, order cost and holding cost")
        return {"eoq": str(eoq_quantity(annual_demand, order_cost, holding_cost))}

    def reorder_point(self, sku: str, lead_days: int, exclude_sales_ids: list[int] | None = None) -> dict:
        if isinstance(lead_days, bool) or not isinstance(lead_days, int) or lead_days < 0: raise ValueError("Invalid lead days")
        status = self.list_inventory(); p = self._product(status, sku)
        daily = dec(self.estimate_demand(sku, exclude_sales_ids)["daily"])
        return {"sku": sku, "reorder_point": str(daily * lead_days + p["safety_stock"]),
                "inventory_position": p["on_hand"] + p["on_order"]}

    @staticmethod
    def _product(status: dict, sku: str) -> dict:
        for product in status["products"]:
            if product["sku"] == sku: return product
        raise ValueError("Unknown or inactive SKU")

    def predict_stockout(self, sku: str, exclude_sales_ids: list[int] | None = None) -> dict:
        status = self.list_inventory(); p = self._product(status, sku)
        daily = dec(self.estimate_demand(sku, exclude_sales_ids)["daily"])
        today = date.fromisoformat(status["simulated_date"])
        if daily == 0: return {"sku": sku, "stockout_date": None, "horizon_days": 366}
        receipts: dict[date, int] = {}
        for order in self._rpc("inventory_orders"):
            if order["status"] == "sent" and order.get("due_on"):
                due = date.fromisoformat(order["due_on"])
                for line in order["lines"]:
                    if line["sku"] == sku: receipts[due] = receipts.get(due, 0) + line["quantity"]
        balance = dec(p["on_hand"])
        for day in range(366):
            current = today + timedelta(days=day); balance += receipts.get(current, 0)
            if balance < daily: return {"sku": sku, "stockout_date": current.isoformat(), "horizon_days": 366}
            balance -= daily
        return {"sku": sku, "stockout_date": None, "horizon_days": 366}

    def order_total_cost(self, supplier: str, lines: list[dict]) -> dict:
        status = self.list_inventory(); enriched = []
        for line in lines:
            p = self._product(status, line["sku"]); qty = positive_int(line["quantity"])
            if qty + p["reserved_units"] > p["cumulative_cap"]: raise ValueError("Cumulative cap exceeded")
            option = next((x for x in self.get_supplier_options(line["sku"]) if x["supplier"] == supplier), None)
            if option is None: raise ValueError("Supplier does not offer SKU")
            enriched.append({"sku": line["sku"], "quantity": qty, "option": option})
        return basket_cost(enriched)

    def create_purchase_order(self, supplier: str, lines: list[dict], idempotency_key: str) -> dict:
        if not idempotency_key.strip(): raise ValueError("Idempotency key required")
        # Existing keys are validated by the database before cap/budget calculations.
        for line in lines: positive_int(line["quantity"])
        return self._rpc("create_inventory_draft", {"supplier_name": supplier, "requested_lines": lines, "request_key": idempotency_key})

    def send_purchase_order(self, order_id: str) -> dict:
        return self._rpc("send_inventory_order", {"order_id": order_id})

    def log_decision(self, decision: dict) -> int:
        return self._rpc("log_inventory_decision", {"expected_run_id": self.list_inventory()["run_id"], "decision_data": decision})

    def reset_scenario(self, scenario: str) -> str:
        """Notebook-only administrative operation; not a model tool."""
        return self._rpc("reset_inventory_demo", {"requested_scenario": scenario})

    def receive_due(self) -> dict:
        """Notebook-only administrative operation; does not advance the clock."""
        return self._rpc("receive_due_inventory_orders")

    def advance_clock(self, days: int) -> str:
        """Notebook-only explicit clock advancement."""
        return self._rpc("advance_inventory_clock", {"days_forward": positive_int(days, 'days')})

    def plan_orders(self, lead_overrides: list[dict] | None = None, exclusions: list[dict] | None = None) -> dict:
        """Urgency-first heuristic, not a global optimum; overrides require cited evidence."""
        status = self.list_inventory(); today = date.fromisoformat(status["simulated_date"])
        deadline = date.fromisoformat(status["deadline"]); budget = dec(status["budget"]) - dec(status["reserved"])
        overrides = {}; messages = {m["id"]:m for m in self.get_supplier_messages()}; excluded_by_sku = {}
        for entry in exclusions or []:
            if entry["sku"] in excluded_by_sku: raise ValueError("Duplicate SKU exclusions")
            self._product(status, entry["sku"])
            excluded_by_sku[entry["sku"]] = entry["sales_ids"]
        for o in lead_overrides or []:
            if not isinstance(o.get("lead_days"), int) or isinstance(o.get("lead_days"), bool) or o["lead_days"] < 0 or not str(o.get("evidence", "")).strip():
                raise ValueError("Each lead override needs nonnegative integer days and evidence")
            message = messages.get(o.get("message_id"))
            if not message or message.get("supplier") != o["supplier"] or message.get("sku") not in (None, o["sku"]) or o["evidence"] not in message.get("message", "") or str(o["lead_days"]) not in o["evidence"]:
                raise ValueError("Lead override evidence must quote a current matching supplier message")
            key = (o["sku"], o["supplier"])
            if key in overrides: raise ValueError("Duplicate lead override")
            overrides[key] = o
        ranked = []
        for p in status["products"]:
            excluded = excluded_by_sku.get(p["sku"], [])
            d = self.estimate_demand(p["sku"], excluded); daily = dec(d["daily"])
            if daily == 0: continue
            stockout = self.predict_stockout(p["sku"], excluded)["stockout_date"]
            ranked.append((stockout or '9999-12-31', p["sku"], p, daily))
        ranked.sort(key=lambda x: (x[0], x[1])); groups: dict[str, list[dict]] = {}; notes = []
        for stockout, sku, p, daily in ranked:
            if stockout == '9999-12-31' or date.fromisoformat(stockout) > deadline: continue
            limit = p["cumulative_cap"] - p["reserved_units"]
            choices = []
            for option in self.get_supplier_options(sku):
                ov = overrides.get((sku, option["supplier"]))
                lead = ov["lead_days"] if ov else option["lead_days"]
                due = today + timedelta(days=lead)
                candidates = candidate_quantities(daily * 365, dec(p["annual_holding_rate"]), option, limit)
                needed = max(ZERO, daily * max((deadline - today).days + 1, 0) + dec(p["safety_stock"]) - dec(p["on_hand"] + p["on_order"]))
                minimum_needed = rounded_pack(needed, option["pack_size"], option["moq"])
                if minimum_needed <= limit: candidates = sorted(set(candidates + [minimum_needed]))
                for qty in candidates:
                    if qty < needed: continue
                    try: cost = dec(basket_cost([{"sku":sku,"quantity":qty,"option":option}])["total"])
                    except ValueError: continue
                    price = unit_price(option, qty)
                    annual_cost = (daily * 365 / qty) * (cost - price * qty) + daily * 365 * price + dec(qty) * price * dec(p["annual_holding_rate"]) / 2
                    gap = due > date.fromisoformat(stockout)
                    choices.append((due > deadline, gap, due if gap else date.min, annual_cost, cost, option["supplier"], qty, option, due, ov))
            if not choices:
                notes.append({"sku":sku,"reason":"No feasible quantity meets projected deadline demand within the remaining cap."}); continue
            _, gap, _, _, _, supplier, qty, option, due, ov = min(choices, key=lambda x: x[:7])
            groups.setdefault(supplier, []).append({"sku":sku,"quantity":qty,"option":option,"due":due.isoformat(),"gap":gap,"evidence":ov.get("evidence") if ov else None,"message_id":ov.get("message_id") if ov else None,"urgency":stockout})
            if gap: notes.append({"sku":sku,"reason":"A stockout is projected before the selected delivery; the gap is not solved."})
        # Remove least urgent packs until grouped delivered costs fit the remaining shared budget.
        while groups:
            costs = {}
            for supplier, lines in list(groups.items()):
                try: costs[supplier] = dec(basket_cost(lines)["total"])
                except ValueError:
                    notes.append({"supplier":supplier,"reason":"Supplier minimum cannot be met after shrinking."}); del groups[supplier]
            if sum(costs.values(), ZERO) <= budget: break
            candidates = [(line["urgency"], line["sku"], supplier, line) for supplier, lines in groups.items() for line in lines]
            if not candidates: break
            _, sku, supplier, line = max(candidates, key=lambda x:(x[0],x[1],x[2]))
            line["quantity"] -= line["option"]["pack_size"]
            if not any(n.get("sku") == sku and n.get("reason", "").startswith("Quantity reduced") for n in notes):
                notes.append({"sku":sku,"reason":"Quantity reduced to fit budget; projected demand may remain uncovered."})
            if line["quantity"] < line["option"]["moq"]:
                groups[supplier].remove(line); notes.append({"sku":sku,"reason":"Removed to fit budget."})
                if not groups[supplier]: del groups[supplier]
        orders = []
        for supplier, lines in groups.items():
            cost = basket_cost(lines); cost["analysis"] = [{k:l[k] for k in ("sku","due","gap","evidence","message_id")} for l in lines]; orders.append(cost)
        return {"method":"urgency-first heuristic; not a global optimum", "budget_remaining":money(budget),
                "planned_total":money(sum((dec(x["total"]) for x in orders),ZERO)), "orders":orders,"notes":notes}
