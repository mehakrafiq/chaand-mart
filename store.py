"""Data layer for the Chaand Mart help desk.

Everything that reads or changes orders, stock, refund/exchange requests and
chat logs lives here, so the AI tools and the admin buttons share the same rules
(14-day window, dispatch stage, stock checks). Nothing in this file trusts the
language model: every policy is enforced in code.
"""

import calendar
import csv
import json
import os
import re
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
ORDERS = BASE / "orders.csv"
STOCK = BASE / "stock.csv"
# Separate from agent.py's refunds.csv / exchanges.csv so the CLI keeps working.
REFUNDS = BASE / "refund_requests.csv"
EXCHANGES = BASE / "exchange_requests.csv"
CHAT_DIR = BASE / "chat_logs"

WINDOW_DAYS = 14
LOW_STOCK = 2

REFUND_FIELDS = ["request_id", "order_id", "customer", "item", "size", "amount_pkr", "kind",
                 "reason", "status", "requested_at", "decided_at", "chat_id"]
EXCHANGE_FIELDS = ["request_id", "order_id", "customer", "item", "old_size", "new_size", "kind",
                   "status", "requested_at", "decided_at", "chat_id"]

STAGE_LABELS = {
    "warehouse": "In our warehouse",
    "in_transit": "On the way",
    "delivered": "Delivered",
    "cancelled": "Cancelled",
    "unknown": "Status unclear",
}

_lock = threading.RLock()


# ---------------------------------------------------------------- basics

def today() -> date:
    """Today's date. Set CHAAND_TODAY=YYYY-MM-DD in .env to demo another day."""
    override = os.environ.get("CHAAND_TODAY", "").strip()
    if override:
        try:
            return date.fromisoformat(override)
        except ValueError:
            pass
    return date.today()


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def valid_order_id(order_id) -> bool:
    return re.fullmatch(r"\d{4}", str(order_id).strip()) is not None


def _read(path: Path) -> list[dict]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _fields(path: Path, default: list[str]) -> list[str]:
    if path.exists() and path.stat().st_size:
        with open(path, newline="", encoding="utf-8") as f:
            header = next(csv.reader(f), None)
            if header:
                return header
    return default


def _write(path: Path, rows: list[dict], fields: list[str]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, path)


def _append(path: Path, row: dict, fields: list[str]) -> None:
    is_new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if is_new:
            writer.writeheader()
        writer.writerow(row)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6].upper()}"


# ---------------------------------------------------------------- orders

def orders() -> list[dict]:
    return _read(ORDERS)


def get_order(order_id) -> dict | None:
    order_id = str(order_id).strip()
    for row in orders():
        if row["order_id"].strip() == order_id:
            return row
    return None


def _update_order(order_id: str, **changes) -> None:
    with _lock:
        rows = orders()
        for row in rows:
            if row["order_id"].strip() == str(order_id).strip():
                row.update(changes)
        _write(ORDERS, rows, _fields(ORDERS, list(rows[0].keys()) if rows else []))


_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
_MONTHS.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})
_DELIVERED = re.compile(r"delivered on (\d{1,2})(?:st|nd|rd|th)? ([a-z]+)(?:,? (\d{4}))?")
_TRANSIT_WORDS = ("with ", "arriving", "dispatched", "shipped", "in transit", "out for delivery", "on the way")
_WAREHOUSE_WORDS = ("packed", "warehouse", "processing", "confirmed", "placed", "awaiting dispatch")


def _infer_date(day: int, month: int, year: int | None) -> date | None:
    try:
        if year:
            return date(year, month, day)
        guess = date(today().year, month, day)
        # A delivery date can't be in the future, so it must be last year's.
        return guess if guess <= today() else date(today().year - 1, month, day)
    except ValueError:
        return None


def order_stage(order: dict) -> dict:
    """Work out where an order is and whether its 14-day window is open."""
    status = (order.get("status") or "").strip().lower()
    info = {"stage": "unknown", "label": STAGE_LABELS["unknown"], "delivered_on": None,
            "days_since_delivery": None, "window_open": False, "window_ends": None, "days_left": None}

    if status.startswith("cancelled"):
        info.update(stage="cancelled", label=STAGE_LABELS["cancelled"])
        return info

    match = _DELIVERED.search(status)
    if match:
        day, month_name, year = match.groups()
        month = _MONTHS.get(month_name)
        delivered = _infer_date(int(day), month, int(year) if year else None) if month else None
        info.update(stage="delivered", label=STAGE_LABELS["delivered"])
        if delivered:
            days = (today() - delivered).days
            ends = delivered + timedelta(days=WINDOW_DAYS)
            info.update(delivered_on=delivered, days_since_delivery=days, window_ends=ends,
                        window_open=0 <= days <= WINDOW_DAYS,
                        days_left=max(0, (ends - today()).days))
        return info

    if any(word in status for word in _TRANSIT_WORDS):
        info.update(stage="in_transit", label=STAGE_LABELS["in_transit"])
    elif any(word in status for word in _WAREHOUSE_WORDS):
        info.update(stage="warehouse", label=STAGE_LABELS["warehouse"])
    return info


def window_text(stage: dict) -> str:
    """Short human-readable description of the return window."""
    if stage["stage"] == "warehouse":
        return "Not dispatched: can be cancelled or resized now"
    if stage["stage"] == "in_transit":
        return "On the way: window opens on delivery"
    if stage["stage"] == "cancelled":
        return "Cancelled"
    if stage["stage"] == "delivered":
        if not stage["delivered_on"]:
            return "Delivery date unclear: staff to check"
        ends = stage["window_ends"].strftime("%d %b %Y")
        if stage["window_open"]:
            return f"Open: {stage['days_left']} day(s) left (until {ends})"
        return f"Closed on {ends}"
    return "Status unclear: staff to check"


# ---------------------------------------------------------------- stock

def stock() -> list[dict]:
    return _read(STOCK)


def stock_level(item: str, size: str) -> int | None:
    for row in stock():
        if row["item"].strip().lower() == item.strip().lower() and \
                row["size"].strip().lower() == str(size).strip().lower():
            return int(row["pieces"])
    return None


def sizes_in_stock(item: str) -> list[str]:
    return [row["size"] for row in stock()
            if row["item"].strip().lower() == item.strip().lower() and int(row["pieces"]) > 0]


def find_stock(search: str, size: str) -> dict:
    """Loose item search (any part of the name), exact size."""
    search, size = str(search).strip().lower(), str(size).strip().lower()
    if not search or not size:
        return {"error": "item and size must both be given"}
    matched = None
    for row in stock():
        if search in row["item"].lower():
            matched = row["item"]
            if row["size"].strip().lower() == size:
                pieces = int(row["pieces"])
                return {"item": row["item"], "size": row["size"], "pieces": pieces,
                        "available": pieces > 0}
    if matched:
        return {"error": f"'{matched}' is not stocked in size {size.upper()}",
                "sizes_in_stock": sizes_in_stock(matched)}
    return {"error": "Item not found"}


def browse_stock(search: str = "") -> list[dict]:
    """Every item matching the search (all items if empty) with sizes in / out of stock."""
    search = str(search or "").strip().lower()
    words = [w for w in re.split(r"\W+", search) if w]
    items: dict[str, dict] = {}
    for row in stock():
        name = row["item"]
        if words and not all(w in name.lower() for w in words):
            continue
        entry = items.setdefault(name, {"item": name, "in_stock": {}, "out_of_stock": []})
        pieces = int(row["pieces"])
        if pieces > 0:
            entry["in_stock"][row["size"]] = pieces
        else:
            entry["out_of_stock"].append(row["size"])
    return list(items.values())


def _adjust_stock(item: str, size: str, delta: int) -> None:
    with _lock:
        rows = stock()
        for row in rows:
            if row["item"].strip().lower() == item.strip().lower() and \
                    row["size"].strip().lower() == str(size).strip().lower():
                row["pieces"] = str(max(0, int(row["pieces"]) + delta))
        _write(STOCK, rows, _fields(STOCK, ["item", "size", "pieces"]))


# ---------------------------------------------------------------- requests

def refunds() -> list[dict]:
    return _read(REFUNDS)


def exchanges() -> list[dict]:
    return _read(EXCHANGES)


def _open_request(order_id: str) -> dict | None:
    for row in refunds():
        if row["order_id"] == order_id and row["status"] in ("pending", "approved"):
            return {"type": row["kind"], **row}
    for row in exchanges():
        if row["order_id"] == order_id and row["status"] == "pending":
            return {"type": row["kind"], **row}
    return None


def _refusal(stage: dict, what: str) -> dict | None:
    """Return a policy refusal for this stage, or None if the request may go ahead."""
    s = stage["stage"]
    if s == "cancelled":
        return {"allowed": False, "reason": "This order has already been cancelled."}
    if s == "in_transit":
        return {"allowed": False, "reason": f"The order is on its way. A {what} can be requested "
                                            f"once it is delivered, within {WINDOW_DAYS} days of delivery."}
    if s == "unknown" or (s == "delivered" and not stage["delivered_on"]):
        return {"allowed": False, "reason": "We could not confirm this order's delivery status. "
                                            "A staff member needs to review it: email help@chaandmart.com."}
    if s == "delivered" and not stage["window_open"]:
        return {"allowed": False,
                "reason": f"The {WINDOW_DAYS}-day {what} window closed on "
                          f"{stage['window_ends'].strftime('%d %B %Y')} "
                          f"(delivered {stage['delivered_on'].strftime('%d %B %Y')})."}
    return None


def create_refund_request(order: dict, reason: str, chat_id: str = "") -> dict:
    with _lock:
        oid = order["order_id"].strip()
        existing = _open_request(oid)
        if existing:
            return {"allowed": False, "existing_request": existing["request_id"],
                    "reason": f"There is already a {existing['type']} request for this order "
                              f"(status: {existing['status']}). Staff will follow up on it."}
        stage = order_stage(order)
        refusal = _refusal(stage, "refund")
        if refusal:
            return refusal
        kind = "cancellation" if stage["stage"] == "warehouse" else "refund"
        row = {"request_id": _new_id("RF"), "order_id": oid, "customer": order["customer"],
               "item": order["item"], "size": order["size"], "amount_pkr": order["price_pkr"],
               "kind": kind, "reason": reason, "status": "pending", "requested_at": now_str(),
               "decided_at": "", "chat_id": chat_id}
        _append(REFUNDS, row, REFUND_FIELDS)
        return {"allowed": True, "request_id": row["request_id"], "kind": kind,
                "status": "pending staff approval", "amount_pkr": order["price_pkr"]}


def create_exchange_request(order: dict, new_size: str, chat_id: str = "") -> dict:
    with _lock:
        oid = order["order_id"].strip()
        new_size = str(new_size).strip().upper()
        if new_size.lower() == order["size"].strip().lower():
            return {"allowed": False, "reason": f"The order is already size {order['size']}."}
        existing = _open_request(oid)
        if existing:
            return {"allowed": False, "existing_request": existing["request_id"],
                    "reason": f"There is already a {existing['type']} request for this order "
                              f"(status: {existing['status']})."}
        stage = order_stage(order)
        refusal = _refusal(stage, "exchange")
        if refusal:
            return refusal
        pieces = stock_level(order["item"], new_size)
        if pieces is None:
            return {"allowed": False, "reason": f"{order['item']} is not made in size {new_size}.",
                    "sizes_in_stock": sizes_in_stock(order["item"])}
        if pieces <= 0:
            return {"allowed": False, "reason": f"Size {new_size} is out of stock.",
                    "sizes_in_stock": sizes_in_stock(order["item"])}
        kind = "pre-dispatch" if stage["stage"] == "warehouse" else "exchange"
        row = {"request_id": _new_id("EX"), "order_id": oid, "customer": order["customer"],
               "item": order["item"], "old_size": order["size"], "new_size": new_size,
               "kind": kind, "status": "pending", "requested_at": now_str(), "decided_at": "",
               "chat_id": chat_id}
        _append(EXCHANGES, row, EXCHANGE_FIELDS)
        return {"allowed": True, "request_id": row["request_id"], "kind": kind,
                "status": "pending staff action"}


def _set_status(path: Path, fields: list[str], request_id: str, status: str) -> None:
    rows = _read(path)
    for row in rows:
        if row["request_id"] == request_id:
            row["status"], row["decided_at"] = status, now_str()
    _write(path, rows, fields)


def _cancel_order(order: dict) -> None:
    _update_order(order["order_id"], status=f"cancelled on {today().day} {today():%B} (by staff)")
    _adjust_stock(order["item"], order["size"], +1)  # the packed piece goes back on the shelf


def _resize_order(order: dict, new_size: str) -> None:
    _adjust_stock(order["item"], new_size, -1)
    _adjust_stock(order["item"], order["size"], +1)
    _update_order(order["order_id"], size=new_size)


def decide_refund(request_id: str, approve: bool) -> tuple[bool, str]:
    """Staff decision on a refund or cancellation. Returns (ok, message)."""
    with _lock:
        req = next((r for r in refunds() if r["request_id"] == request_id), None)
        if not req or req["status"] != "pending":
            return False, "This request is no longer pending."
        if not approve:
            _set_status(REFUNDS, REFUND_FIELDS, request_id, "rejected")
            return True, f"Request {request_id} rejected."
        order = get_order(req["order_id"])
        if req["kind"] == "cancellation":
            if not order or order_stage(order)["stage"] != "warehouse":
                return False, "The order has left the warehouse, so it can't be cancelled now."
            _cancel_order(order)
        _set_status(REFUNDS, REFUND_FIELDS, request_id, "approved")
        return True, f"{req['kind'].title()} approved: PKR {req['amount_pkr']} back to {req['customer']}."


def decide_exchange(request_id: str, approve: bool) -> tuple[bool, str]:
    with _lock:
        req = next((r for r in exchanges() if r["request_id"] == request_id), None)
        if not req or req["status"] != "pending":
            return False, "This request is no longer pending."
        if not approve:
            _set_status(EXCHANGES, EXCHANGE_FIELDS, request_id, "rejected")
            return True, f"Exchange {request_id} rejected."
        if (stock_level(req["item"], req["new_size"]) or 0) <= 0:
            return False, f"Size {req['new_size']} is out of stock now."
        order = get_order(req["order_id"])
        if req["kind"] == "pre-dispatch":
            if not order or order_stage(order)["stage"] != "warehouse":
                return False, "The order has left the warehouse, so the size can't be swapped before dispatch."
            _resize_order(order, req["new_size"])
        else:
            _adjust_stock(req["item"], req["new_size"], -1)  # replacement goes out
        _set_status(EXCHANGES, EXCHANGE_FIELDS, request_id, "processed")
        return True, f"Exchange processed: order {req['order_id']} → size {req['new_size']}."


def admin_cancel_order(order_id: str) -> tuple[bool, str]:
    """Staff cancels an order that hasn't left the warehouse yet, on the spot."""
    with _lock:
        order = get_order(order_id)
        if not order or order_stage(order)["stage"] != "warehouse":
            return False, "Only orders still in the warehouse can be cancelled on the spot."
        for req in refunds():  # close any open request for this order
            if req["order_id"] == order_id and req["status"] == "pending":
                _set_status(REFUNDS, REFUND_FIELDS, req["request_id"], "approved")
                break
        else:
            _append(REFUNDS, {"request_id": _new_id("RF"), "order_id": order_id,
                              "customer": order["customer"], "item": order["item"],
                              "size": order["size"], "amount_pkr": order["price_pkr"],
                              "kind": "cancellation", "reason": "Cancelled by staff before dispatch",
                              "status": "approved", "requested_at": now_str(),
                              "decided_at": now_str(), "chat_id": ""}, REFUND_FIELDS)
        for req in exchanges():  # a cancelled order can't be resized any more
            if req["order_id"] == order_id and req["status"] == "pending":
                _set_status(EXCHANGES, EXCHANGE_FIELDS, req["request_id"], "rejected")
        _cancel_order(order)
        return True, f"Order {order_id} cancelled. PKR {order['price_pkr']} to be returned to {order['customer']}."


def admin_change_size(order_id: str, new_size: str) -> tuple[bool, str]:
    """Staff swaps the size of an order that hasn't left the warehouse yet, on the spot."""
    with _lock:
        order = get_order(order_id)
        if not order or order_stage(order)["stage"] != "warehouse":
            return False, "Only orders still in the warehouse can be resized on the spot."
        if new_size.lower() == order["size"].lower():
            return False, "That is already the order's size."
        if (stock_level(order["item"], new_size) or 0) <= 0:
            return False, f"Size {new_size} is out of stock."
        matched_request = False
        for req in exchanges():  # close open requests: the matching one is fulfilled, others superseded
            if req["order_id"] == order_id and req["status"] == "pending":
                same = req["new_size"].lower() == new_size.lower()
                matched_request = matched_request or same
                _set_status(EXCHANGES, EXCHANGE_FIELDS, req["request_id"],
                            "processed" if same else "rejected")
        if not matched_request:
            _append(EXCHANGES, {"request_id": _new_id("EX"), "order_id": order_id,
                                "customer": order["customer"], "item": order["item"],
                                "old_size": order["size"], "new_size": new_size,
                                "kind": "pre-dispatch", "status": "processed",
                                "requested_at": now_str(), "decided_at": now_str(),
                                "chat_id": ""}, EXCHANGE_FIELDS)
        _resize_order(order, new_size)
        return True, f"Order {order_id} changed from size {order['size']} to {new_size} before dispatch."


# ---------------------------------------------------------------- chat logs

def _chat_path(chat_id: str) -> Path:
    if not re.fullmatch(r"CH-[0-9A-F]{6}", chat_id):
        raise ValueError("bad chat id")
    return CHAT_DIR / f"{chat_id}.json"


def new_chat(customer_name: str) -> dict:
    CHAT_DIR.mkdir(exist_ok=True)
    chat = {"id": _new_id("CH"), "customer_name": customer_name.strip(), "started_at": now_str(),
            "updated_at": now_str(), "admin_seen_at": "", "orders": [], "had_error": False,
            "messages": []}
    save_chat(chat)
    return chat


def save_chat(chat: dict) -> None:
    with _lock:
        CHAT_DIR.mkdir(exist_ok=True)
        path = _chat_path(chat["id"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(chat, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)


def load_chat(chat_id: str) -> dict | None:
    try:
        return json.loads(_chat_path(chat_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def add_message(chat_id: str, role: str, text: str, steps: list | None = None,
                error: str = "", orders_seen: list | None = None) -> dict | None:
    """Append one message to a chat log (re-reading the file so admin's 'seen' mark survives)."""
    with _lock:
        chat = load_chat(chat_id)
        if chat is None:
            return None
        msg = {"role": role, "text": text, "time": now_str()}
        if steps:
            msg["steps"] = steps
        if error:
            msg["error"] = error
            chat["had_error"] = True
        chat["messages"].append(msg)
        for oid in orders_seen or []:
            if oid not in chat["orders"]:
                chat["orders"].append(oid)
        chat["updated_at"] = msg["time"]
        save_chat(chat)
        return chat


def list_chats() -> list[dict]:
    if not CHAT_DIR.exists():
        return []
    chats = []
    for path in CHAT_DIR.glob("CH-*.json"):
        try:
            chats.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return sorted(chats, key=lambda c: c.get("updated_at", ""), reverse=True)


def mark_seen(chat_id: str) -> None:
    with _lock:
        chat = load_chat(chat_id)
        if chat:
            chat["admin_seen_at"] = now_str()
            save_chat(chat)


def chat_flag(chat: dict) -> str:
    """'new' (never opened by staff), 'unread' (customer wrote since), or ''."""
    if not chat.get("admin_seen_at"):
        return "new"
    customer_times = [m["time"] for m in chat["messages"] if m["role"] == "customer"]
    if customer_times and max(customer_times) > chat["admin_seen_at"]:
        return "unread"
    return ""
