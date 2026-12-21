import csv
import os
import re
import sys
from datetime import datetime

from dotenv import load_dotenv
from google import genai
from google.genai import types


# Read a CSV file and return its rows as a list of dictionaries
def read_csv(filename):
    with open(filename, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# An order number is exactly 4 digits
def valid_order_id(order_id):
    return re.fullmatch(r"\d{4}", str(order_id).strip()) is not None


# Add one row to a CSV file; write the header first if the file is new
def append_row(filename, header, row):
    is_new = not os.path.exists(filename) or os.path.getsize(filename) == 0
    with open(filename, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if is_new:
            writer.writerow(header)
        writer.writerow(row)


# Current time as text, e.g. 2026-11-16 13:20:05
def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# Find one order by its order number
def look_up_order(order_id):
    try:
        if not valid_order_id(order_id):
            return {"error": "order_id must be a 4-digit number, e.g. 1203"}
        for row in read_csv("orders.csv"):
            if row["order_id"].strip() == str(order_id).strip():
                return row
        return {"error": "Order not found"}
    except Exception as e:
        return {"error": f"look_up_order failed: {e}"}


# Count how many pieces of an item in a given size are in stock
def check_stock(item, size):
    try:
        # Lowercase the search text so capital letters don't matter
        search = str(item).strip().lower()
        size = str(size).strip().lower()
        if not search or not size:
            return {"error": "item and size must both be given"}
        matched_item = False
        for row in read_csv("stock.csv"):
            # Loose match: the search text can be any part of the item name
            if search in row["item"].lower():
                matched_item = True
                if row["size"].strip().lower() == size:
                    return int(row["pieces"])
        if matched_item:
            return {"error": "Item found, but that size is not stocked"}
        return {"error": "Item not found"}
    except Exception as e:
        return {"error": f"check_stock failed: {e}"}


# Record a size-exchange request. It only writes a row; a person arranges the exchange.
def request_exchange(order_id, new_size):
    try:
        if not valid_order_id(order_id):
            return {"error": "order_id must be a 4-digit number, e.g. 1203"}
        new_size = str(new_size).strip()
        if not new_size:
            return {"error": "new_size must be given, e.g. M"}
        order = look_up_order(order_id)
        if "error" in order:
            return order
        append_row("exchanges.csv", ["order_id", "new_size", "time"],
                   [str(order_id).strip(), new_size, now()])
        return {
            "status": "exchange requested",
            "order_id": str(order_id).strip(),
            "new_size": new_size,
            "note": "Recorded only. A staff member will arrange the exchange.",
        }
    except Exception as e:
        return {"error": f"request_exchange failed: {e}"}


# Refund an order. The human approval check lives HERE, in code, not in Gemini's instructions.
def issue_refund(order_id, reason):
    try:
        if not valid_order_id(order_id):
            return {"error": "order_id must be a 4-digit number, e.g. 1203"}
        reason = str(reason).strip()
        if not reason:
            return {"error": "reason must be given"}
        order = look_up_order(order_id)
        if "error" in order:
            return order

        # Show the refund to the person at the terminal
        print("\n  --- REFUND REQUEST ---")
        print(f"  Order:    {order['order_id']}")
        print(f"  Customer: {order['customer']}")
        print(f"  Amount:   PKR {order['price_pkr']}")
        print(f"  Reason:   {reason}")
        try:
            answer = input("  Approve this refund? (y/n) ")
        except (EOFError, KeyboardInterrupt):
            answer = ""  # no answer at all counts as "no"

        # Only an exact "y" moves money; anything else is a refusal
        if answer.strip().lower() != "y":
            return {"status": "refused by staff"}
        append_row("refunds.csv", ["order_id", "customer", "amount_pkr", "reason", "time"],
                   [order["order_id"], order["customer"], order["price_pkr"], reason, now()])
        return {"status": "refunded"}
    except Exception as e:
        return {"error": f"issue_refund failed: {e}"}


ORDER_ID_PROP = {
    "type": "string",
    "description": "The 4-digit order number the customer wrote, e.g. 1203. Never guess it.",
}

# Describe our four functions to Gemini. Each description is a contract:
# what it does, when to use it, when NOT to use it, the inputs, and what it returns.
TOOLS = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="look_up_order",
            description=(
                "WHAT: Reads one order (customer, item, size, price in PKR, city, status). Changes nothing. "
                "USE WHEN: you need the facts of an order, e.g. what was bought, its size, or whether it was "
                "delivered, before answering or before an exchange or refund. "
                "DO NOT USE: to check stock (use check_stock) or to change anything. "
                "INPUT: order_id, a 4-digit number such as 1203. "
                "RETURNS: a dictionary with order_id, customer, item, size, price_pkr, city, status; "
                "or {'error': '...'} if the number is not 4 digits or the order does not exist."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {"order_id": ORDER_ID_PROP},
                "required": ["order_id"],
            },
        ),
        types.FunctionDeclaration(
            name="check_stock",
            description=(
                "WHAT: Counts the pieces in stock for an item in one size. Changes nothing. "
                "USE WHEN: a customer wants a different size and you must know if it is available, "
                "before request_exchange. "
                "DO NOT USE: to look up an order (use look_up_order). "
                "INPUTS: item = item name or part of it, e.g. khaddar kurta (capitals do not matter); "
                "size = e.g. S, M, L, XL or 40. "
                "RETURNS: a whole number of pieces (0 means out of stock); "
                "or {'error': '...'} if the item is not found or that size is not stocked."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "item": {"type": "string", "description": "Item name or part of it, e.g. khaddar kurta"},
                    "size": {"type": "string", "description": "Size, e.g. S, M, L, XL or 40"},
                },
                "required": ["item", "size"],
            },
        ),
        types.FunctionDeclaration(
            name="request_exchange",
            description=(
                "WHAT: Records a request to exchange an order for another size (adds a row to exchanges.csv). "
                "It only records the request; a staff member arranges the actual exchange, so never tell the "
                "customer the exchange is already done. "
                "USE WHEN: the customer asks for a different size AND check_stock showed that size is in stock. "
                "DO NOT USE: if the customer wants money back (use issue_refund), if the size is out of stock, "
                "or if the customer has not given an order number. "
                "INPUTS: order_id = 4-digit number such as 1203; new_size = the size wanted, e.g. M or 40. "
                "RETURNS: {'status': 'exchange requested', ...} on success; "
                "or {'error': '...'} if the order_id is invalid or the order is not found."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "order_id": ORDER_ID_PROP,
                    "new_size": {"type": "string", "description": "The size the customer wants, e.g. M, L or 40"},
                },
                "required": ["order_id", "new_size"],
            },
        ),
        types.FunctionDeclaration(
            name="issue_refund",
            description=(
                "WHAT: Asks staff to refund the full order amount to the customer. This moves money, so a "
                "person at the terminal must approve every refund; the program asks them and this cannot be skipped. "
                "USE WHEN: the customer clearly asks for their money back (e.g. item damaged or wrong) and "
                "has given an order number. "
                "DO NOT USE: if the customer only wants a different size (use request_exchange), only asks a "
                "question or about status, or has not given an order number. Never call it twice for the same order. "
                "INPUTS: order_id = 4-digit number such as 1203; reason = short plain-text reason, e.g. arrived torn. "
                "RETURNS: {'status': 'refunded'} if staff approved; "
                "{'status': 'refused by staff'} if staff said no or did not answer (tell the customer a person "
                "will follow up; do not retry); "
                "or {'error': '...'} if the order_id is invalid or the order is not found."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "order_id": ORDER_ID_PROP,
                    "reason": {"type": "string", "description": "Short reason in the customer's words, e.g. arrived torn"},
                },
                "required": ["order_id", "reason"],
            },
        ),
    ]
)


# Rules for Gemini: never invent an order number
SYSTEM_INSTRUCTION = (
    "Only use an order number the customer actually wrote in their message. "
    "If they did not give one, ask them for it. Never guess an order number."
)


if __name__ == "__main__":
    # Load GEMINI_API_KEY from the .env file (the key is never printed)
    load_dotenv()
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    # The customer message comes from the command line
    message = sys.argv[1]

    # Map tool names to our real Python functions
    functions = {
        "look_up_order": look_up_order,
        "check_stock": check_stock,
        "request_exchange": request_exchange,
        "issue_refund": issue_refund,
    }

    # The conversation so far; it starts with the customer's message
    history = [types.Content(role="user", parts=[types.Part(text=message)])]
    config = types.GenerateContentConfig(
        # Rules for Gemini: never invent an order number
        system_instruction=SYSTEM_INSTRUCTION,
        tools=[TOOLS],
        # We run the loop ourselves, so switch automatic function calling off
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )

    total_tokens = 0
    final_reply = "(no plain-text answer after 5 turns)"
    turns = 0

    for turn in range(1, 6):  # at most 5 turns
        turns = turn
        # Send the whole conversation and the tools to Gemini
        response = client.models.generate_content(
            model="gemini-3.1-flash-lite", contents=history, config=config
        )
        usage = response.usage_metadata
        total_tokens += usage.total_token_count
        print(f"TURN {turn}  (sent {usage.prompt_token_count} tokens)")

        reply = response.candidates[0].content
        calls = [p.function_call for p in reply.parts if p.function_call]

        # No tool asked for: Gemini answered in plain text, so we are done
        if not calls:
            final_reply = response.text
            break

        # Keep Gemini's request in the conversation, then run each tool it asked for
        history.append(reply)
        results = []
        for call in calls:
            args = dict(call.args)
            shown = ", ".join(f'{k}="{v}"' for k, v in args.items())
            print(f"  Gemini asks: {call.name}({shown})")
            try:
                result = functions[call.name](**args)
            except Exception as e:  # unknown tool or wrong arguments: tell Gemini, don't crash
                result = {"error": f"could not run {call.name}: {e}"}
            print(f"  Tool returns: {result}")
            # Gemini wants tool results wrapped in a response dictionary
            results.append(types.Part.from_function_response(
                name=call.name,
                response={"result": result},
            ))
        # Add the tool results to the conversation and loop to send everything again
        history.append(types.Content(role="user", parts=results))

    print("\nFinal reply:", final_reply)
    print(f"Turns: {turns}   Total tokens: {total_tokens}")
