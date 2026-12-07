"""Deterministic inventory calculations backed only by narrow Supabase RPCs."""
from __future__ import annotations

import os
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlsplit

class ToolInputError(ValueError):
    """A request was rejected before a write was attempted."""


class ToolWriteError(Exception):
    """A write RPC was attempted but its outcome is unknown."""


ZERO = Decimal(0)


def dec(value: Any) -> Decimal:
    try:
        value = Decimal(str(value))
    except InvalidOperation:
        raise ToolInputError('A numeric value is required') from None
    if not value.is_finite():
        raise ToolInputError("Values must be finite")
    return value


def money(value: Any) -> str:
    return str(dec(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def positive_int(value: Any, label: str = "quantity") -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ToolInputError(f"{label} must be a positive integer")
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
        raise ToolInputError("Basket must contain at least one line")
    first = lines[0]["option"]
    supplier = first["supplier"]
    seen = set(); merchandise = ZERO; details = []
    for line in lines:
        sku = line["sku"]; option = line["option"]; qty = positive_int(line["quantity"])
        if sku in seen or option["supplier"] != supplier:
            raise ToolInputError("Lines must have unique SKUs and one supplier")
        seen.add(sku)
        if qty < option["moq"] or qty % option["pack_size"]:
            raise ToolInputError("Quantity violates MOQ or pack size")
        price = unit_price(option, qty); merchandise += price * qty
        details.append({"sku": sku, "quantity": qty, "unit_price": money(price)})
    if merchandise < dec(first["minimum_order"]):
        raise ToolInputError("Supplier minimum order not met")
    fee = dec(first["order_fee"])
    shipping = dec(first["shipping_fee"]) if merchandise < dec(first["free_shipping_threshold"]) else ZERO
    return {"supplier": supplier, "lines": details, "merchandise": money(merchandise),
            "order_fee": money(fee), "shipping": money(shipping), "total": money(merchandise + fee + shipping)}


def eoq_quantity(annual_demand: Any, order_cost: Any, holding_cost: Any) -> Decimal:
    d, s, h = map(dec, (annual_demand, order_cost, holding_cost))
    if min(d, s, h) < 0:
        raise ToolInputError("EOQ inputs cannot be negative")
    if d == 0:
        return ZERO
    if h == 0:
        raise ToolInputError("Holding cost must be positive when demand is positive")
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


def planning_horizon(today: date, deadline: date) -> date:
    raw = os.getenv('PLANNING_WINDOW_DAYS', '14')
    try:
        days = int(raw)
    except ValueError:
        raise ToolInputError('PLANNING_WINDOW_DAYS must be a nonnegative integer') from None
    if days < 0: raise ToolInputError('PLANNING_WINDOW_DAYS must be a nonnegative integer')
    return max(deadline, today + timedelta(days=days))


def sent_receipts(status: dict, sku: str, shifts: dict | None = None) -> list[dict]:
    receipts = []
    for order in status.get('orders', []):
        if order.get('status') != 'sent': continue
        for line in order.get('lines', []):
            if line.get('sku') != sku: continue
            if not order.get('due_on'): raise ToolInputError('Sent order has no due date')
            receipts.append({'order_id':order['id'], 'due_on':(shifts or {}).get(str(order['id']), {}).get('effective_due_on', order['due_on']), 'quantity':line['quantity']})
    return receipts


def project_stockout(today: date, on_hand: Any, daily: Decimal, receipts: list[dict]) -> str | None:
    if daily == 0: return None
    by_date = {}
    for receipt in receipts:
        due = date.fromisoformat(receipt['due_on'])
        by_date[due] = by_date.get(due, 0) + receipt['quantity']
    balance = dec(on_hand)
    for offset in range(366):
        current = today + timedelta(days=offset)
        balance += by_date.get(current, 0)
        if balance < daily: return current.isoformat()
        balance -= daily
    return None


def scalar(value: Decimal):
    rounded = value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return int(rounded) if rounded == rounded.to_integral_value() else float(rounded)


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
        if not url or not key: raise ToolInputError("SUPABASE_URL and SUPABASE_KEY are required")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ToolInputError("SUPABASE_URL must be an HTTPS project API origin")
        return cls(create_client(url, key))

    def _rpc(self, name: str, args: dict | None = None) -> Any:
        return self._client.rpc(name, args or {}).execute().data

    def _write_rpc(self, name: str, args: dict) -> Any:
        try:
            return self._rpc(name, args)
        except Exception:
            raise ToolWriteError('Write RPC outcome unknown') from None

    def list_inventory(self) -> dict:
        status = dict(self._rpc("inventory_status"))
        status["orders"] = self._rpc("inventory_orders")
        return status

    def get_sales_history(self, sku: str) -> list[dict]:
        return self._rpc("inventory_sales_history", {"requested_sku": sku, "days_back": 90})

    def _validated_overrides(self, entries: list[dict], requested_sku: str | None = None) -> dict:
        overrides = {}
        messages = {m['id']:m for m in self.get_supplier_messages()} if entries else {}
        for entry in entries:
            sku, supplier = entry.get('sku'), entry.get('supplier')
            days, evidence = entry.get('lead_days'), entry.get('evidence')
            if requested_sku is not None and sku != requested_sku:
                raise ToolInputError('Override SKU must match the requested SKU')
            if isinstance(days, bool) or not isinstance(days, int) or days < 0 or not isinstance(evidence, str) or not evidence.strip():
                raise ToolInputError('Each lead override needs nonnegative integer days and evidence')
            message = messages.get(entry.get('message_id'))
            if (not message or message.get('supplier') != supplier or message.get('sku') not in (None, sku)
                or evidence not in message.get('message', '') or str(days) not in evidence):
                raise ToolInputError('Lead override evidence must quote a current matching supplier message')
            options = self._rpc('inventory_supplier_options', {'requested_sku':sku})
            if not any(option['supplier'] == supplier for option in options):
                raise ToolInputError('Supplier does not offer the requested SKU')
            key = (sku, supplier)
            if key in overrides: raise ToolInputError('Duplicate lead override')
            overrides[key] = entry
        return overrides

    def _validated_order_delays(self, entries: list[dict], status: dict) -> dict:
        if not entries: return {}
        orders = {str(o['id']):o for o in status.get('orders', [])}
        messages = {m['id']:m for m in self.get_supplier_messages()}
        shifts = {}
        for entry in entries:
            order_id = str(entry.get('order_id', ''))
            order = orders.get(order_id); message = messages.get(entry.get('message_id'))
            if order_id in shifts: raise ToolInputError('Duplicate order delay')
            if not order or order.get('status') != 'sent' or not order.get('due_on'):
                raise ToolInputError('Order delay requires a current-run sent order')
            if not message or message.get('supplier') != order.get('supplier'):
                raise ToolInputError('Order delay requires a visible message from the order supplier')
            sku = message.get('sku'); offer = message.get('supplier_offers_sku')
            if ((sku is None and offer is not None) or
                (sku is not None and (offer is not True or not any(line.get('sku') == sku for line in order.get('lines', []))))):
                raise ToolInputError('Order delay message must match an offered order SKU or be a general message')
            evidence = entry.get('evidence')
            if not isinstance(evidence, str) or not evidence.strip() or evidence not in message.get('message', '') or not re.search(r'\d', evidence):
                raise ToolInputError('Order delay evidence must be an exact quote containing a number')
            try:
                due = date.fromisoformat(entry.get('effective_due_on', ''))
                original = date.fromisoformat(order['due_on'])
            except (TypeError, ValueError):
                raise ToolInputError('Order delay dates must be valid ISO dates') from None
            if due < original: raise ToolInputError('Effective due date cannot precede the original due date')
            shifts[order_id] = {'order_id':order_id, 'original_due_on':original.isoformat(),
                                'effective_due_on':due.isoformat(), 'message_id':entry['message_id'], 'evidence':evidence}
        return shifts

    def get_supplier_options(self, sku: str, lead_overrides: list[dict] | None = None) -> list[dict]:
        overrides = self._validated_overrides(lead_overrides or [], sku)
        today = date.fromisoformat(self.list_inventory()['simulated_date'])
        options = self._rpc('inventory_supplier_options', {'requested_sku':sku})
        result = []
        for option in options:
            item = dict(option)
            override = overrides.get((sku, item['supplier']))
            lead = override['lead_days'] if override else item['lead_days']
            item.update({'effective_lead_days':lead, 'expected_due_on':(today + timedelta(days=lead)).isoformat()})
            if override: item.update({'message_id':override['message_id'], 'evidence':override['evidence']})
            result.append(item)
        return result

    def get_supplier_messages(self) -> list[dict]:
        """Add offer facts; None also means the options RPC could not verify an SKU."""
        messages = self._rpc("inventory_messages")
        offers = {(row['supplier'], row['sku']) for row in self._rpc('inventory_supplier_offers')}
        result = []
        for raw in messages:
            item = {key: value for key, value in raw.items() if key != 'kind'}
            sku = item.get('sku')
            item['supplier_offers_sku'] = None if sku is None else (item.get('supplier'), sku) in offers
            result.append(item)
        return result

    def estimate_demand(self, sku: str, exclude_sales_ids: list[int] | None = None) -> dict:
        rows = self.get_sales_history(sku); excluded = exclude_sales_ids or []
        today = date.fromisoformat(self.list_inventory()["simulated_date"])
        if any(not today - timedelta(days=90) <= date.fromisoformat(r["sale_date"]) < today for r in rows):
            raise ToolInputError("Sales history contains a date outside the requested window")
        if len({r["id"] for r in rows}) != len(rows) or len({r["sale_date"] for r in rows}) != len(rows):
            raise ToolInputError("Sales history contains duplicate IDs or dates")
        if any(isinstance(i, bool) or not isinstance(i, int) or i <= 0 for i in excluded) or len(set(excluded)) != len(excluded):
            raise ToolInputError("Exclusions must be unique positive sales IDs")
        allowed = {r["id"] for r in rows if r.get("annotation")}
        if not set(excluded) <= allowed: raise ToolInputError("Only annotated in-window sales for this SKU may be excluded")
        total = sum((dec(r["quantity"]) for r in rows if r["id"] not in excluded), ZERO)
        daily = total / Decimal(90)
        return {"sku": sku, "daily": str(daily), "annual": str(daily * 365), "excluded_sales_ids": excluded,
                "unmet_in_window": sum(r['unmet_quantity'] for r in rows),
                "note": "Demand is estimated from units sold; unmet demand in the window means true demand may be higher. Excluding a daily aggregate also removes its ordinary sales; denominator remains 90."}

    def calculate_eoq(self, annual_demand: str | None = None, order_cost: str | None = None,
                      holding_cost: str | None = None, sku: str | None = None,
                      supplier: str | None = None, exclude_sales_ids: list[int] | None = None) -> dict:
        if sku is not None or supplier is not None:
            if not sku or not supplier or any(x is not None for x in (annual_demand, order_cost, holding_cost)):
                raise ToolInputError("Provide either SKU and supplier or the three direct EOQ inputs")
            product = self._product(self.list_inventory(), sku)
            offer = next((o for o in self.get_supplier_options(sku) if o['supplier'] == supplier), None)
            if offer is None: raise ToolInputError("Supplier does not offer SKU")
            demand = self.estimate_demand(sku, exclude_sales_ids)
            annual = dec(demand['annual']); setup = dec(offer['order_fee'])
            holding = dec(offer['unit_price']) * dec(product['annual_holding_rate'])
            return {'sku':sku, 'supplier':supplier, 'eoq':str(eoq_quantity(annual,setup,holding)),
                    'annual_demand':str(annual), 'order_cost':money(setup), 'holding_cost':str(holding),
                    'unit_price':money(offer['unit_price']), 'excluded_sales_ids':exclude_sales_ids or [],
                    'note':'Uses master base price; the planner separately evaluates all-unit discount candidates.'}
        if exclude_sales_ids or any(x is None for x in (annual_demand,order_cost,holding_cost)):
            raise ToolInputError("Supply annual demand, order cost and holding cost")
        return {"eoq": str(eoq_quantity(annual_demand, order_cost, holding_cost))}

    def reorder_point(self, sku: str, lead_days: int, exclude_sales_ids: list[int] | None = None, order_delays: list[dict] | None = None) -> dict:
        if isinstance(lead_days, bool) or not isinstance(lead_days, int) or lead_days < 0: raise ToolInputError("Invalid lead days")
        status = self.list_inventory(); p = self._product(status, sku)
        daily = dec(self.estimate_demand(sku, exclude_sales_ids)["daily"])
        today = date.fromisoformat(status['simulated_date'])
        cutoff = today + timedelta(days=lead_days)
        shifts = self._validated_order_delays(order_delays or [], status)
        receipts = sent_receipts(status, sku, shifts)
        late = [r for r in receipts if date.fromisoformat(r['due_on']) > cutoff]
        counted = sum(r['quantity'] for r in receipts if date.fromisoformat(r['due_on']) <= cutoff)
        position = p['on_hand'] + counted
        threshold = daily * lead_days + p['safety_stock']
        return {'sku':sku, 'reorder_point':str(threshold), 'inventory_position':position,
                'below_reorder_point':dec(position) < threshold,
                'on_order_total':sum(r['quantity'] for r in receipts), 'excluded_late_orders':late,
                'stockout_date':project_stockout(today, p['on_hand'], daily, receipts), 'shifted_orders':list(shifts.values())}

    @staticmethod
    def _product(status: dict, sku: str) -> dict:
        for product in status["products"]:
            if product["sku"] == sku: return product
        raise ToolInputError("Unknown or inactive SKU")

    def predict_stockout(self, sku: str, exclude_sales_ids: list[int] | None = None, order_delays: list[dict] | None = None) -> dict:
        status = self.list_inventory(); p = self._product(status, sku)
        daily = dec(self.estimate_demand(sku, exclude_sales_ids)['daily'])
        today = date.fromisoformat(status['simulated_date'])
        shifts = self._validated_order_delays(order_delays or [], status)
        return {'sku':sku, 'stockout_date':project_stockout(today, p['on_hand'], daily, sent_receipts(status, sku, shifts)),
                'stockout_without_open_orders':project_stockout(today, p['on_hand'], daily, []),
                'horizon_days':366, 'shifted_orders':list(shifts.values())}

    def order_total_cost(self, supplier: str, lines: list[dict]) -> dict:
        status = self.list_inventory(); enriched = []
        for line in lines:
            p = self._product(status, line["sku"]); qty = positive_int(line["quantity"])
            if qty + p["reserved_units"] > p["cumulative_cap"]: raise ToolInputError("Cumulative cap exceeded")
            option = next((x for x in self.get_supplier_options(line["sku"]) if x["supplier"] == supplier), None)
            if option is None: raise ToolInputError("Supplier does not offer SKU")
            enriched.append({"sku": line["sku"], "quantity": qty, "option": option})
        return basket_cost(enriched)

    def create_purchase_order(self, supplier: str, lines: list[dict], idempotency_key: str) -> dict:
        if not idempotency_key.strip(): raise ToolInputError("Idempotency key required")
        # Existing keys are validated by the database before cap/budget calculations.
        for line in lines: positive_int(line["quantity"])
        return self._write_rpc("create_inventory_draft", {"supplier_name": supplier, "requested_lines": lines, "request_key": idempotency_key})

    def cancel_purchase_order(self, order_id: str, reason: str, message_id: int | None = None) -> dict:
        return self._write_rpc('cancel_inventory_order', {'order_id':order_id, 'reason':reason, 'message_id':message_id})

    def send_purchase_order(self, order_id: str) -> dict:
        return self._write_rpc("send_inventory_order", {"order_id": order_id})

    def log_decision(self, decision: dict) -> int:
        return self._write_rpc("log_inventory_decision", {"expected_run_id": self.list_inventory()["run_id"], "decision_data": decision})

    def reset_scenario(self, scenario: str, seed: int = 42) -> str:
        """Notebook-only administrative operation; not a model tool."""
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 2147483647:
            raise ToolInputError('Seed must be an integer between 0 and 2147483647')
        return self._rpc("reset_inventory_demo_seeded", {"requested_scenario": scenario, 'seed':seed})

    def get_supplier_messages_admin(self) -> list[dict]:
        return self._rpc('inventory_messages_admin')

    def advance_clock_and_receive(self, days: int) -> dict:
        positive_int(days, 'days')
        if days > 60: raise ToolInputError('days must be between 1 and 60')
        return self._rpc('advance_inventory_simulation', {'days_forward':days})

    def plan_orders(self, lead_overrides: list[dict] | None = None, exclusions: list[dict] | None = None, order_delays: list[dict] | None = None) -> dict:
        """Urgency-first heuristic, not a global optimum; overrides require cited evidence."""
        status = self.list_inventory(); today = date.fromisoformat(status["simulated_date"])
        deadline = date.fromisoformat(status["deadline"]); horizon = planning_horizon(today, deadline); budget = dec(status["budget"]) - dec(status["reserved"])
        overrides = self._validated_overrides(lead_overrides or []); shifts = self._validated_order_delays(order_delays or [], status); excluded_by_sku = {}
        for entry in exclusions or []:
            if entry["sku"] in excluded_by_sku: raise ToolInputError("Duplicate SKU exclusions")
            self._product(status, entry["sku"])
            excluded_by_sku[entry["sku"]] = entry["sales_ids"]
        ranked = []
        for p in status["products"]:
            excluded = excluded_by_sku.get(p["sku"], [])
            d = self.estimate_demand(p["sku"], excluded); daily = dec(d["daily"])
            if daily == 0: continue
            stockout = project_stockout(today, p["on_hand"], daily, sent_receipts(status, p["sku"], shifts))
            ranked.append((stockout or '9999-12-31', p["sku"], p, daily))
        ranked.sort(key=lambda x: (x[0], x[1])); groups: dict[str, list[dict]] = {}; notes = []
        for stockout, sku, p, daily in ranked:
            if stockout == '9999-12-31' or date.fromisoformat(stockout) > horizon: continue
            limit = p["cumulative_cap"] - p["reserved_units"]
            choices = []; fallback = []
            receipts = sent_receipts(status, sku, shifts)
            for option in self.get_supplier_options(sku):
                ov = overrides.get((sku, option["supplier"]))
                lead = ov["lead_days"] if ov else option["lead_days"]
                due = today + timedelta(days=lead)
                candidates = candidate_quantities(daily * 365, dec(p["annual_holding_rate"]), option, limit)
                needed = max([ZERO] + [dec(p['safety_stock']) + daily * ((day - today).days + 1) - dec(p['on_hand']) - sum((dec(r['quantity']) for r in receipts if date.fromisoformat(r['due_on']) <= day), ZERO)
                                       for day in (today + timedelta(days=i) for i in range(max((due-today).days, 0), (horizon-today).days + 1))])
                minimum_needed = rounded_pack(needed, option["pack_size"], option["moq"])
                if minimum_needed <= limit: candidates = sorted(set(candidates + [minimum_needed]))
                for qty in candidates:
                    try: cost = dec(basket_cost([{"sku":sku,"quantity":qty,"option":option}])["total"])
                    except ValueError: continue
                    price = unit_price(option, qty)
                    annual_cost = (daily * 365 / qty) * (cost - price * qty) + daily * 365 * price + dec(qty) * price * dec(p["annual_holding_rate"]) / 2
                    gap = due > date.fromisoformat(stockout)
                    item = (due > horizon, gap, due if gap else date.min, annual_cost, cost, option["supplier"], qty, option, due, ov, needed)
                    if qty >= needed: choices.append(item)
                    else: fallback.append(item)
            if not choices and fallback:
                best_quantity = max(item[6] for item in fallback)
                choices = [item for item in fallback if item[6] == best_quantity]
            if not choices:
                notes.append({"sku":sku,"reason":"No feasible quantity within the remaining cap."}); continue
            _, gap, _, _, _, supplier, qty, option, due, ov, needed = min(choices, key=lambda x: x[:7])
            balance = dec(p['on_hand']); shortages = []
            for i in range(max((due-today).days, 0)):
                day = today + timedelta(days=i)
                balance += sum((dec(r['quantity']) for r in receipts if date.fromisoformat(r['due_on']) == day), ZERO)
                short = max(ZERO, daily - balance)
                if short: shortages.append((day, short))
                balance = max(ZERO, balance - daily)
            uncoverable = ({'from':shortages[0][0].isoformat(), 'to':shortages[-1][0].isoformat(),
                            'units_short':scalar(sum((v for _, v in shortages), ZERO))} if shortages else None)
            groups.setdefault(supplier, []).append({"sku":sku,"quantity":qty,"option":option,"due":due.isoformat(),"gap":gap,"evidence":ov.get("evidence") if ov else None,"message_id":ov.get("message_id") if ov else None,"urgency":stockout,"needed":needed,"uncoverable_days":uncoverable})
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
            cost = basket_cost(lines); cost['analysis'] = []
            for line in lines:
                detail = {k:line[k] for k in ('sku','due','gap','evidence','message_id','uncoverable_days')}
                planned = line['quantity']; needed = line['needed']
                detail.update({'needed':scalar(needed), 'planned':planned, 'covers_horizon':dec(planned) >= needed})
                detail['uncovered_after_plan'] = ({'needed':scalar(needed), 'planned':planned,
                    'units_short':scalar(needed-dec(planned)),
                    'note':'Planned quantity covers less than the planning horizon needs.'} if dec(planned) < needed else None)
                cost['analysis'].append(detail)
            orders.append(cost)
        return {"method":"urgency-first heuristic; not a global optimum", "budget_remaining":money(budget),
                "planned_total":money(sum((dec(x["total"]) for x in orders),ZERO)), "planning_horizon":horizon.isoformat(), "shifted_orders":list(shifts.values()), "orders":orders,"notes":notes}
