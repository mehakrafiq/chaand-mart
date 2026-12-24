# Book Server: the Chaand Mart MCP server

# test_change
## 1. What it does

Book Server is the order desk for **Chaand Mart's women's garments and shoes**, packaged as an MCP server so any AI agent can use it: our Streamlit help desk, a Slack bot, or Claude Code. Through it an agent can answer questions about the women's garments and shoes we sell (prices, sizes, what's in stock). It can also request a new order for an item in stock, look up an order's status, and process a size exchange. It **cannot process refunds**: there is no refund tool, so customers who want money back are sent to help@chaandmart.com. Only **Claude Code** can edit stock counts directly, through one extra staff tool that no other connection can see. The only other way stock changes is a processed exchange, which moves one piece. All shop rules (14-day exchange window, stock checks, one open request per order) come from `store.py`, so the server follows the same rules as the Streamlit help desk.

## 2. Its tools

| Name | What it does | Inputs | Returns | Reads only or changes data |
|---|---|---|---|---|
| `book_browse_catalog` | Lists the women's garments and shoes we sell, with price and sizes in / out of stock | `search` (optional, e.g. `"khussa"`) | `items`: list of `{item, type, price_pkr, in_stock, out_of_stock}` | Reads only |
| `book_check_size` | Says how many pieces of one women's item are in stock in one size | `item`, `size` | `{item, size, pieces, available, price_pkr}` | Reads only |
| `book_request_order` | Requests a new order for an in-stock women's item. Saved as **pending** for staff to confirm; stock is not touched | `customer`, `item`, `size`, `city` | `{request_id, status: "pending staff confirmation", item, size, price_pkr, city}` | Changes data (`order_requests.csv`) |
| `book_order_status` | Looks up one order, but only if the name matches the order | `order_id` (4 digits), `customer` | `{order_id, customer, item, size, price_pkr, city, status, stage, exchange_window}` (never the staff `note`) | Reads only |
| `book_request_exchange` | Exchanges an order for another size if the shop rules allow it, then carries it out. One exchange per order | `order_id`, `customer`, `new_size` | `{request_id, kind, status: "processed", message}` or `{allowed: false, reason}` | Changes data (`exchange_requests.csv`, `stock.csv`, `orders.csv`) |
| `book_update_inventory` | **Staff only, Claude Code only.** Sets or adjusts the stock count of an item/size; can add a new size to an existing item | `item`, `size`, `pieces`, `mode` (`"set"` or `"add"`) | `{item, size, pieces_before, pieces_after, new_size_added}` | Changes data (`stock.csv`) |

**Who sees which tools:**

| Connection | How it starts | Tools |
|---|---|---|
| Claude Code (staff) | stdio, `--role claude-code` + admin key | all 6 |
| Streamlit app, Slack bot, other agents | HTTP, `--http` + bearer token | the first 5 (no inventory tool) |

## 3. Examples and errors

These are real results from test runs against copies of the shop's CSVs, with the date set to 15 November 2026.

**`book_browse_catalog`**
```
call:    {"search": ""}
returns: {"items": [
           {"item": "Blue khaddar kurta", "type": "garment", "price_pkr": 4500,
            "in_stock": {"S": 4, "L": 6, "XL": 2}, "out_of_stock": ["M"]},
           {"item": "Embroidered khussa, golden", "type": "shoes", "price_pkr": 3800,
            "in_stock": {"37": 4, "38": 6, "39": 3}, "out_of_stock": []}]}
```
Errors: nothing matches (or the item is a men's item) → `{"items": [], "message": "No women's garments or shoes match that search."}`

**`book_check_size`**
```
call:    {"item": "khussa", "size": "38"}
returns: {"item": "Embroidered khussa, golden", "size": "38", "pieces": 6, "available": true, "price_pkr": 3800}
```
Errors:
- men's item → `{"error": "This server only covers women's garments and shoes, and that item is not one of them."}`
- unknown item → `{"error": "We don't sell an item with that name. Use book_browse_catalog to see what we have."}`
- size not made → `{"error": "... is not made in size 44.", "sizes_in_stock": [...]}`
- vague name → `{"error": "More than one item matches. Use a longer part of the name.", "matching_items": [...]}`

**`book_request_order`**
```
call:    {"customer": "Hina", "item": "khussa", "size": "39", "city": "Multan"}
returns: {"request_id": "OR-C21029", "status": "pending staff confirmation",
          "item": "Embroidered khussa, golden", "size": "39", "price_pkr": 3800, "city": "Multan"}
```
Errors:
- sold out → `{"error": "Blue khaddar kurta is not in stock in size M.", "sizes_in_stock": ["S", "L", "XL"]}`
- missing name or city → `{"error": "customer and city must both be given."}`
- plus the item errors listed under `book_check_size`

**`book_order_status`**
```
call:    {"order_id": "1203", "customer": "Ayesha"}
returns: {"order_id": "1203", "customer": "Ayesha", "item": "Blue khaddar kurta", "size": "S",
          "price_pkr": 4500, "city": "Lahore", "status": "delivered on 4 November",
          "stage": "Delivered", "exchange_window": "Open: 3 day(s) left (until 18 Nov 2026)"}
```
Errors:
- wrong name, or no such order (same message either way, so nobody can probe other people's order numbers) → `{"error": "No order with that number is linked to that name. Ask the customer to double-check it, or email help@chaandmart.com."}`
- bad number → `{"error": "order_id must be a 4-digit number, e.g. 1203."}`

**`book_request_exchange`**
```
call:    {"order_id": "2058", "customer": "Sana", "new_size": "39"}
returns: {"request_id": "EX-25440B", "kind": "exchange", "status": "processed",
          "message": "Exchange processed: order 2058 → size 39."}
```
Errors (`allowed: false` with a reason from the shop rules):
- already exchanged once → `{"allowed": false, "existing_request": "EX-BA951A", "reason": "This order already has an exchange (status: processed). For anything more, email help@chaandmart.com."}`
- still on the way → `{"allowed": false, "reason": "The order is on its way. A exchange can be requested once it is delivered, within 14 days of delivery."}`
- sold out → `{"allowed": false, "reason": "Size M is out of stock.", "sizes_in_stock": ["S", "L", "XL"]}`
- other refusals: the 14-day window closed, already that size, an open request already exists, the order was cancelled
- plus the name/number errors listed under `book_order_status`

**`book_update_inventory`** (Claude Code only)
```
call:    {"item": "khussa", "size": "38", "pieces": 10}
returns: {"item": "Embroidered khussa, golden", "size": "38", "pieces_before": 6, "pieces_after": 10, "new_size_added": false}

call:    {"item": "khussa", "size": "40", "pieces": 2}
returns: {"item": "Embroidered khussa, golden", "size": "40", "pieces_before": 0, "pieces_after": 2, "new_size_added": true}
```
Errors:
- `{"error": "With mode='set', pieces must be 0 or more."}`
- `{"error": "More than one item matches. Use a longer part of the name.", "matching_items": ["Blue khaddar kurta", "Men's white cotton kurta pajama"]}`
- `{"error": "No item with that name in stock.csv. Add new items to stock.csv and catalog.csv by hand."}`

**Errors from the connection itself**
- calling the inventory tool from Streamlit, Slack or any other HTTP client → `Unknown tool: book_update_inventory`
- calling a refund tool → `Unknown tool: issue_refund` (there isn't one)
- HTTP request without the right token → `HTTP 401 {"error": "missing or wrong bearer token"}`

## 4. How to connect

**Setup (once).** Install the dependencies with `uv sync` (the `mcp` package is in `pyproject.toml`). Then add these lines to `.env`, each with its own long random value:

```
INVENTORY_ADMIN_KEY=a-long-random-secret-for-claude-code
BOOK_SERVER_TOKEN=a-different-long-random-secret-for-http
```

**Claude Code** (the only connection that can update inventory). Run this once in a terminal, using the same value as `INVENTORY_ADMIN_KEY`:

```
claude mcp add book-server -e BOOK_SERVER_ADMIN_KEY=<same value as INVENTORY_ADMIN_KEY> -- uv run --directory "D:/Edversity/Batch01/Students/Week06/S17_Starter files/chaand_agent" python book_server.py --role claude-code
```

Claude Code starts the server itself. Check it with `/mcp` inside Claude Code. If the key is wrong or missing, the server refuses to start.

**Streamlit app.** Start the server in HTTP mode in its own terminal:

```
uv run python book_server.py --http
```

It listens on `http://127.0.0.1:8765/mcp`. Then call it from any Streamlit page:

```python
import book_client
result = book_client.call_tool("book_order_status", order_id="1203", customer="Ayesha")
```

`book_client.py` reads `BOOK_SERVER_URL` (optional) and `BOOK_SERVER_TOKEN` from `.env`.

**Slack bot or your own agent.** Slack can't talk to MCP servers by itself. Your Slack bot (the program that reads Slack messages and calls an AI) connects to Book Server as an MCP client over HTTP with these settings:

```json
{
  "url": "https://<your-public-address>/mcp",
  "headers": { "Authorization": "Bearer <BOOK_SERVER_TOKEN>" }
}
```

To reach the server from outside your computer, put a tunnel (e.g. ngrok or Cloudflare Tunnel) in front of port 8765. Then add the tunnel's host name to `.env`, for example `BOOK_SERVER_ALLOWED_HOSTS=abc.ngrok-free.app`. Optional settings: `BOOK_SERVER_HOST` (default `127.0.0.1`) and `BOOK_SERVER_PORT` (default `8765`).

## 5. Its limits

- **It cannot tell a real name from a made-up one.** Order lookups and exchanges check only that the name typed matches the name on the order. Anyone who knows (or guesses) both an order number and the customer's name can see that order and exchange it.
- **"Only Claude Code" means "whoever has the admin key".** The inventory tool appears only when the server is started over stdio with a key that matches `INVENTORY_ADMIN_KEY`. Anyone who can read `.env` or Claude Code's settings on that computer can do the same.
- **Exchanges go through with no staff check.** If the shop rules allow an exchange, it is carried out immediately and stock moves. Each order gets one exchange; a second one needs staff via email. To make staff approve each one in the Admin Console instead, set `AUTO_PROCESS_EXCHANGES = False` in `book_server.py`.
- **A new order request is not an order.** It waits in `order_requests.csv` for staff, and stock is not held for it, so the size can sell out before staff confirm.
- **No refunds and no payments.** It can't take money or give it back.
- **"Women's" comes from `catalog.csv`.** An item added to `stock.csv` stays invisible to customers until it is also added to `catalog.csv` as `women` / `garment` or `shoes`.
- **One writer at a time is guaranteed only inside one program.** If the Streamlit app and Book Server write the same CSV at the same instant, one change can be lost.
