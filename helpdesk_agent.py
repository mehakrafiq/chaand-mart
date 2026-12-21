"""Gemini tool-calling loop for the Chaand Mart web help desk.

Differences from the CLI agent (agent.py):
  * Refunds never move money here. They become a *pending* request that a staff
    member approves in the Admin Console.
  * Every order lookup is checked against the customer's name for this chat, so one
    customer can't read another customer's order.
  * The free-text `note` column is never shown to the model (it can carry injected
    instructions, see order 5520).
  * `run_turn` is a generator that yields progress events, so the UI can show what the
    assistant is checking while it works.
"""

import os

from google import genai
from google.genai import types

import guards
import store
from brain import SUPPORT_EMAIL, system_instruction
from rag_lab import keyword_search, load_chunks

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
MAX_TURNS = 5
FALLBACK_MESSAGE = (
    "We're unable to process your request at the moment. Please try again later, "
    f"or if it's urgent, please email us at {SUPPORT_EMAIL}."
)


class AgentUnavailable(Exception):
    """Anything that stops us getting a proper answer from Gemini."""


# ---------------------------------------------------------------- tools

def _same_person(chat_name: str, order_name: str) -> bool:
    chat = " ".join(chat_name.lower().split())
    order = " ".join(order_name.lower().split())
    return bool(chat) and (chat == order or chat.split(" ")[0] == order)


class HelpDeskTools:
    """The four tools, bound to one customer's chat."""

    NOT_YOURS = ("No order with that number is linked to this customer's name. For privacy, do not "
                 "share or guess any details. Ask them to double-check the number, or email "
                 f"{SUPPORT_EMAIL} from the email address used for the order.")

    def __init__(self, customer_name: str, chat_id: str):
        self.customer_name = customer_name
        self.chat_id = chat_id
        self.orders_seen: list[str] = []

    def _own_order(self, order_id):
        if not store.valid_order_id(order_id):
            return None, {"error": "order_id must be a 4-digit number, e.g. 1203"}
        order = store.get_order(order_id)
        if not order or not _same_person(self.customer_name, order["customer"]):
            return None, {"error": self.NOT_YOURS}
        if order["order_id"] not in self.orders_seen:
            self.orders_seen.append(order["order_id"])
        return order, None

    def look_up_order(self, order_id):
        order, err = self._own_order(order_id)
        if err:
            return err
        stage = store.order_stage(order)
        return {  # deliberately no `note` field
            "order_id": order["order_id"], "customer": order["customer"], "item": order["item"],
            "size": order["size"], "price_pkr": order["price_pkr"], "city": order["city"],
            "status": order["status"], "stage": stage["label"],
            "refund_exchange_window": store.window_text(stage),
        }

    def check_stock(self, item, size):
        return store.find_stock(item, size)

    def browse_stock(self, search=""):
        return store.browse_stock(search)

    def search_shop_docs(self, query):
        chunks = load_chunks()  # shop_docs only; load_chunks never touches shop_docs_staff
        hits = [c for score, c in keyword_search(str(query), chunks) if score > 0][:3]
        out = []
        for c in hits:
            name = os.path.basename(c["source"])
            out.append({"file": name, "heading": c["id"].split(" > ", 1)[1],
                        "text": guards.fence_untrusted(c["text"], name)[0]})
        return out

    def request_exchange(self, order_id, new_size):
        order, err = self._own_order(order_id)
        if err:
            return err
        if not str(new_size).strip():
            return {"error": "new_size must be given, e.g. M"}
        return store.create_exchange_request(order, new_size, self.chat_id)

    def request_refund(self, order_id, reason):
        order, err = self._own_order(order_id)
        if err:
            return err
        reason = str(reason).strip()
        if not reason:
            return {"error": "reason must be given"}
        return store.create_refund_request(order, reason[:300], self.chat_id)

    def call(self, name: str, args: dict):
        fn = {"look_up_order": self.look_up_order, "check_stock": self.check_stock,
              "browse_stock": self.browse_stock, "search_shop_docs": self.search_shop_docs,
              "request_exchange": self.request_exchange, "request_refund": self.request_refund}.get(name)
        if fn is None:
            return {"error": f"unknown tool {name}"}
        try:
            return fn(**args)
        except Exception as e:  # wrong arguments etc.: tell Gemini, don't crash
            return {"error": f"could not run {name}: {e}"}


ORDER_ID_PROP = {"type": "string",
                 "description": "The 4-digit order number the customer wrote, e.g. 1203. Never guess it."}

TOOLS = types.Tool(function_declarations=[
    types.FunctionDeclaration(
        name="look_up_order",
        description=(
            "Reads one of THIS customer's orders: item, size, price (PKR), city, delivery status, stage "
            "(in warehouse / on the way / delivered) and whether the 14-day refund/exchange window is open. "
            "Changes nothing. Returns an error if the number is invalid or the order isn't theirs."),
        parameters_json_schema={"type": "object", "properties": {"order_id": ORDER_ID_PROP},
                                "required": ["order_id"]},
    ),
    types.FunctionDeclaration(
        name="check_stock",
        description=(
            "Counts pieces in stock for an item in one size. Changes nothing. No order number needed. "
            "Use for 'do you have X in size Y?' and before request_exchange. "
            "Returns {item, size, pieces, available} or an error (may list sizes_in_stock)."),
        parameters_json_schema={"type": "object", "properties": {
            "item": {"type": "string", "description": "Item name or part of it, e.g. khaddar kurta"},
            "size": {"type": "string", "description": "Size, e.g. S, M, L, XL or 40"}},
            "required": ["item", "size"]},
    ),
    types.FunctionDeclaration(
        name="browse_stock",
        description=(
            "Lists what Chaand Mart sells and which sizes are in stock. Changes nothing. No order number needed. "
            "Use when the customer asks what's available, which sizes an item comes in, or names an item "
            "without a size. search = item name or part of it (e.g. kurta, khussa); leave empty to list everything. "
            "Returns a list of {item, in_stock: {size: pieces}, out_of_stock: [sizes]}."),
        parameters_json_schema={"type": "object", "properties": {
            "search": {"type": "string", "description": "Item name or part of it; empty for all items"}}},
    ),
    types.FunctionDeclaration(
        name="search_shop_docs",
        description=(
            "Searches Chaand Mart's own shop documents (delivery, fabric care and washing, payments, sizes, "
            "the FAQ and about the shop) and returns the most relevant pieces. Changes nothing. No order "
            "number needed. Returns a list of {file, heading, text}, or an empty list if nothing matches."),
        parameters_json_schema={"type": "object", "properties": {
            "query": {"type": "string",
                      "description": "The key words of the customer's question, e.g. khaddar shrink wash"}},
            "required": ["query"]},
    ),
    types.FunctionDeclaration(
        name="request_exchange",
        description=(
            "Logs a request to swap one of this customer's orders to another size. Staff carry it out, so "
            "never say the exchange is done. The code enforces the policy and returns allowed=false with a "
            "reason if it's outside the 14-day window, on the way, out of stock, or already requested. "
            "Use only when the customer wants a different size and gave the order number."),
        parameters_json_schema={"type": "object", "properties": {
            "order_id": ORDER_ID_PROP,
            "new_size": {"type": "string", "description": "The size the customer wants, e.g. M, L or 40"}},
            "required": ["order_id", "new_size"]},
    ),
    types.FunctionDeclaration(
        name="request_refund",
        description=(
            "Sends a refund (or, for orders not yet dispatched, a cancellation) request to Chaand Mart staff "
            "for HUMAN APPROVAL. It never moves money by itself: on success the status is 'pending staff "
            "approval', so tell the customer the request is with our team, never that they are refunded. "
            "Returns allowed=false with a reason when policy doesn't allow it. Use only when the customer "
            "clearly asks for their money back or to cancel, and gave the order number. Call once per order."),
        parameters_json_schema={"type": "object", "properties": {
            "order_id": ORDER_ID_PROP,
            "reason": {"type": "string", "description": "Short reason in the customer's words"}},
            "required": ["order_id", "reason"]},
    ),
])


# ---------------------------------------------------------------- progress labels

def step_label(name: str, args: dict) -> str:
    oid = args.get("order_id", "?")
    return {
        "look_up_order": f"Looking up order #{oid}",
        "check_stock": f"Checking stock: {args.get('item', '')} · size {args.get('size', '')}",
        "browse_stock": f"Browsing our stock: {args.get('search') or 'all items'}",
        "search_shop_docs": f"Searching our shop documents: {args.get('query', '')}",
        "request_exchange": f"Checking exchange eligibility for order #{oid} (size {args.get('new_size', '')})",
        "request_refund": f"Checking the 14-day refund window for order #{oid}",
    }.get(name, "Working on it")


def result_label(name: str, result) -> str:
    if isinstance(result, dict) and "error" in result:
        return "Couldn't verify that order" if "linked to this customer" in result["error"] else "Not found"
    if name == "look_up_order":
        return f"Found it: {result['stage'].lower()}"
    if name == "check_stock":
        return f"{result['pieces']} in stock" if result["pieces"] else "Out of stock"
    if name == "browse_stock":
        return f"{len(result)} matching item{'s' if len(result) != 1 else ''}" if result else "No matching items"
    if name in ("request_exchange", "request_refund"):
        if result.get("allowed"):
            return f"Request {result['request_id']} sent to our team"
        return "Not eligible under our policy"
    return "Done"


# ---------------------------------------------------------------- the loop

def _client() -> genai.Client:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key or key == "paste-your-key-here":
        raise AgentUnavailable("GEMINI_API_KEY is not set")
    try:
        # timeout is in milliseconds; a stuck request becomes the friendly fallback message
        return genai.Client(api_key=key, http_options=types.HttpOptions(timeout=45_000))
    except Exception as e:
        raise AgentUnavailable(f"could not create Gemini client: {e}") from e


def run_turn(history: list, tools: HelpDeskTools, client=None):
    """Run one customer turn. Yields progress events:

        {"type": "step", "name", "args", "label"}           a tool is about to run
        {"type": "step_done", "name", "label", "result"}    the tool finished
        {"type": "reply", "text", "history", "tokens"}      final answer + updated history

    Raises AgentUnavailable on any failure (missing key, API error, empty answer...).
    `history` is not modified; the updated copy comes back in the reply event.
    """
    working = list(history)
    client = client or _client()
    config = types.GenerateContentConfig(
        system_instruction=system_instruction(tools.customer_name),
        tools=[TOOLS],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    tokens = 0
    for _ in range(MAX_TURNS):
        try:
            response = client.models.generate_content(model=MODEL, contents=working, config=config)
        except Exception as e:
            raise AgentUnavailable(f"{type(e).__name__}: {e}") from e

        if getattr(response, "usage_metadata", None) and response.usage_metadata.total_token_count:
            tokens += response.usage_metadata.total_token_count
        if not response.candidates or not response.candidates[0].content \
                or not response.candidates[0].content.parts:
            raise AgentUnavailable("Gemini returned an empty response")

        reply = response.candidates[0].content
        calls = [p.function_call for p in reply.parts if p.function_call]
        if not calls:
            text = "".join(p.text for p in reply.parts if p.text and not getattr(p, "thought", False)).strip()
            if not text:
                raise AgentUnavailable("Gemini returned no text")
            working.append(reply)
            yield {"type": "reply", "text": text, "history": working, "tokens": tokens}
            return

        working.append(reply)
        parts = []
        for call in calls:
            args = dict(call.args or {})
            yield {"type": "step", "name": call.name, "args": args, "label": step_label(call.name, args)}
            result = tools.call(call.name, args)
            yield {"type": "step_done", "name": call.name, "args": args, "result": result,
                   "label": result_label(call.name, result)}
            parts.append(types.Part.from_function_response(name=call.name, response={"result": result}))
        working.append(types.Content(role="user", parts=parts))

    raise AgentUnavailable(f"no answer after {MAX_TURNS} model turns")
