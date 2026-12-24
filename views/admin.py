"""Admin console: live chat logs, refund/exchange approvals, orders and stock."""

import hmac
import html
import os

import pandas as pd
import streamlit as st

import store
import ui

ss = st.session_state
ss.setdefault("admin_chat", None)
ss.setdefault("flash", None)


# ---------------------------------------------------------------- access

def gate() -> None:
    code = os.environ.get("ADMIN_PASSCODE", "").strip()
    if not code:
        st.warning("The admin console is unlocked. Set `ADMIN_PASSCODE` in `.env` so customers can't open it.",
                   icon=":material/lock_open:")
        return
    if ss.get("admin_ok"):
        return
    ui.hero("Chaand Mart Admin Console", "Staff only")
    _, mid, _ = st.columns([1, 1.2, 1])
    with mid, st.form("admin_login"):
        entered = st.text_input("Staff passcode", type="password")
        if st.form_submit_button("Unlock", type="primary", icon=":material/lock:"):
            if hmac.compare_digest(entered.encode(), code.encode()):
                ss.admin_ok = True
                st.rerun()
            st.error("That passcode isn't right.")
    st.stop()


def act(result: tuple[bool, str]) -> None:
    """Run an admin action, remember the outcome for a toast, and refresh the page."""
    ss.flash = result
    st.rerun()


# ---------------------------------------------------------------- data helpers

def open_requests_by_order() -> dict[str, str]:
    out = {}
    for r in store.refunds():
        if r["status"] == "pending":
            out[r["order_id"]] = f"{r['kind']} pending"
    for r in store.exchanges():
        if r["status"] == "pending":
            out.setdefault(r["order_id"], "exchange pending" if r["kind"] == "exchange" else f"{r['kind']} exchange pending")
    return out


def requests_for_chat(chat_id: str) -> list[dict]:
    rows = [{"type": r["kind"], **r} for r in store.refunds() if r["chat_id"] == chat_id]
    rows += [{"type": "exchange" if r["kind"] == "exchange" else f"{r['kind']} exchange", **r} for r in store.exchanges() if r["chat_id"] == chat_id]
    return rows


# ---------------------------------------------------------------- sections

def summary() -> None:
    chats = store.list_chats()
    refunds, exchanges = store.refunds(), store.exchanges()
    attention = sum(1 for c in chats if store.chat_flag(c))
    refunds_pending = sum(1 for r in refunds if r["status"] == "pending")
    ex_pending = sum(1 for r in exchanges if r["status"] == "pending")
    ex_done = sum(1 for r in exchanges if r["status"] == "processed")
    in_warehouse = sum(1 for o in store.orders() if store.order_stage(o)["stage"] == "warehouse")
    out_of_stock = sum(1 for s in store.stock() if int(s["pieces"]) == 0)
    ui.kpis([
        ("New / unread chats", attention, attention > 0),
        ("Refunds awaiting human approval", refunds_pending, refunds_pending > 0),
        ("Exchanges awaiting action", ex_pending, ex_pending > 0),
        ("Exchanges processed", ex_done, False),
        ("Orders not yet dispatched", in_warehouse, False),
        ("Sizes out of stock", out_of_stock, out_of_stock > 0),
    ])


def chat_list_item(chat: dict) -> None:
    flag = store.chat_flag(chat)
    reqs = requests_for_chat(chat["id"])
    badges = ""
    if flag == "new":
        badges += ui.badge("NEW CHAT", "new")
    elif flag == "unread":
        badges += ui.badge("UNREAD", "unread")
    if any(r["status"] == "pending" for r in reqs):
        badges += ui.badge("NEEDS APPROVAL", "unread")
    if chat.get("had_error"):
        badges += ui.badge("AI ERROR", "err")
    n = sum(1 for m in chat["messages"] if m["role"] == "customer")
    orders = ", ".join(f"#{o}" for o in chat.get("orders", [])) or "no order yet"
    selected = ss.admin_chat == chat["id"]
    with st.container(border=True):
        st.markdown(
            f'<div class="t" style="font-weight:700">{html.escape(chat["customer_name"])}{badges}</div>'
            f'<div style="font-size:.78rem;color:var(--muted)"><code>{chat["id"]}</code> · {n} message'
            f'{"s" if n != 1 else ""} · {orders}<br>Last activity {chat["updated_at"][5:16]}</div>',
            unsafe_allow_html=True,
        )
        if st.button("Viewing" if selected else "Open chat", key=f"open_{chat['id']}",
                     type="primary" if selected else "secondary", width="stretch", disabled=selected):
            ss.admin_chat = chat["id"]
            store.mark_seen(chat["id"])
            st.rerun()


def transcript(chat: dict) -> None:
    if store.chat_flag(chat):  # staff is looking at it now, so it's seen
        store.mark_seen(chat["id"])
    reqs = requests_for_chat(chat["id"])
    req_html = " ".join(
        ui.badge(f"{r['request_id']} · {r['type']} · {r['status']}",
                 {"pending": "unread", "approved": "ok", "processed": "ok"}.get(r["status"], "muted"))
        for r in reqs) or "none"
    st.markdown(
        f'<div class="cm-chathead">Conversation with <b>{html.escape(chat["customer_name"])}</b> · '
        f'<code>{chat["id"]}</code> · started {chat["started_at"]}<br>'
        f'Orders discussed: <b>{", ".join("#" + o for o in chat.get("orders", [])) or "none"}</b> · '
        f"Requests: {req_html}</div>",
        unsafe_allow_html=True,
    )
    with st.container(height=560, border=False):
        for m in chat["messages"]:
            st.markdown(ui.bubble(m["role"], m["text"], m["time"], chat["customer_name"],
                                  steps=m.get("steps"), error=bool(m.get("error")),
                                  admin_note=m.get("error", ""), admin_view=True),
                        unsafe_allow_html=True)


@st.fragment(run_every="8s")
def conversations() -> None:
    chats = store.list_chats()
    if not chats:
        st.info("No conversations yet. New customer chats appear here automatically.",
                icon=":material/forum:")
        return
    show = st.segmented_control("Show", ["All", "New & unread", "Needs approval"], default="All",
                                key="chat_filter", label_visibility="collapsed") or "All"
    if show == "New & unread":
        chats = [c for c in chats if store.chat_flag(c)]
    elif show == "Needs approval":
        pending_chats = {r["chat_id"] for r in store.refunds() + store.exchanges() if r["status"] == "pending"}
        chats = [c for c in chats if c["id"] in pending_chats]

    left, right = st.columns([1, 2.3], gap="medium")
    with left:
        st.caption(f"{len(chats)} conversation(s) · refreshes every few seconds")
        with st.container(height=640, border=False):
            for chat in chats:
                chat_list_item(chat)
    with right:
        chat = store.load_chat(ss.admin_chat) if ss.admin_chat else None
        if chat:
            transcript(chat)
        else:
            st.markdown('<div class="cm-card"><div class="t">Pick a conversation</div><div class="s">'
                        "Each conversation is one customer: they give their name when the chat starts and "
                        "get a reference like <code>CH-1A2B3C</code>. Chats marked "
                        f"{ui.badge('NEW CHAT', 'new')} haven't been opened by staff yet.</div></div>",
                        unsafe_allow_html=True)


def stage_line(order_id: str) -> str:
    order = store.get_order(order_id)
    if not order:
        return "order not found"
    stage = store.order_stage(order)
    return f"{stage['label']} · {store.window_text(stage)}"


def approvals() -> None:
    pending_refunds = [r for r in store.refunds() if r["status"] == "pending"]
    pending_ex = [r for r in store.exchanges() if r["status"] == "pending"]

    st.markdown("#### Refunds & cancellations awaiting approval")
    if not pending_refunds:
        st.caption("Nothing waiting. 🎉")
    for r in pending_refunds:
        is_cancel = r["kind"] == "cancellation"
        with st.container(border=True):
            c1, c2 = st.columns([3, 1.3], vertical_alignment="center")
            c1.markdown(
                f'<div class="t" style="font-weight:700">{r["request_id"]} · Order #{r["order_id"]} · '
                f'PKR {html.escape(r["amount_pkr"])}'
                f'{ui.badge("NOT DISPATCHED: CANCEL NOW" if is_cancel else "REFUND", "new" if is_cancel else "unread")}</div>'
                f'<div style="font-size:.84rem;color:var(--muted)">{html.escape(r["customer"])} · '
                f'{html.escape(r["item"])} ({html.escape(r["size"])}) · reason: “{html.escape(r["reason"])}”<br>'
                f'{html.escape(stage_line(r["order_id"]))} · requested {r["requested_at"]}'
                f'{" · chat " + r["chat_id"] if r["chat_id"] else ""}</div>',
                unsafe_allow_html=True,
            )
            with c2:
                if st.button("Cancel & refund" if is_cancel else "Approve refund", key=f"ap_{r['request_id']}",
                             type="primary", icon=":material/check:", width="stretch"):
                    act(store.decide_refund(r["request_id"], True))
                if st.button("Reject", key=f"rj_{r['request_id']}", icon=":material/close:", width="stretch"):
                    act(store.decide_refund(r["request_id"], False))

    st.markdown("#### Exchanges awaiting action")
    if not pending_ex:
        st.caption("Nothing waiting.")
    for r in pending_ex:
        pre = r["kind"] == "pre-dispatch"
        left_in_stock = store.stock_level(r["item"], r["new_size"])
        with st.container(border=True):
            c1, c2 = st.columns([3, 1.3], vertical_alignment="center")
            c1.markdown(
                f'<div class="t" style="font-weight:700">{r["request_id"]} · Order #{r["order_id"]} · '
                f'{html.escape(r["old_size"])} → {html.escape(r["new_size"])}'
                f'{ui.badge("NOT DISPATCHED: SWAP NOW" if pre else "EXCHANGE", "new" if pre else "unread")}</div>'
                f'<div style="font-size:.84rem;color:var(--muted)">{html.escape(r["customer"])} · '
                f'{html.escape(r["item"])} · {left_in_stock if left_in_stock is not None else "?"} in stock '
                f'in size {html.escape(r["new_size"])}<br>{html.escape(stage_line(r["order_id"]))} · '
                f'requested {r["requested_at"]}{" · chat " + r["chat_id"] if r["chat_id"] else ""}</div>',
                unsafe_allow_html=True,
            )
            with c2:
                if st.button("Swap size now" if pre else "Mark processed", key=f"px_{r['request_id']}",
                             type="primary", icon=":material/swap_horiz:", width="stretch"):
                    act(store.decide_exchange(r["request_id"], True))
                if st.button("Reject", key=f"rx_{r['request_id']}", icon=":material/close:", width="stretch"):
                    act(store.decide_exchange(r["request_id"], False))

    with st.expander("Decision history"):
        done_r = [r for r in store.refunds() if r["status"] != "pending"]
        done_x = [r for r in store.exchanges() if r["status"] != "pending"]
        for title, rows in (("Refunds & cancellations", done_r), ("Exchanges", done_x)):
            st.markdown(f"**{title}**")
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            else:
                st.caption("None yet.")


def orders_tab() -> None:
    open_reqs = open_requests_by_order()
    rows = []
    for o in store.orders():
        stage = store.order_stage(o)
        rows.append({
            "Order": o["order_id"], "Customer": o["customer"], "Stage": stage["label"],
            "14-day window": store.window_text(stage), "Open request": open_reqs.get(o["order_id"], ""),
            "Item": o["item"], "Size": o["size"], "Price (PKR)": int(o["price_pkr"]), "City": o["city"],
            "Status": o["status"],
            "Customer note (unverified)": o.get("note", ""),
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(f"Windows are measured from today, {store.today():%d %B %Y}. Order notes are typed by "
               "customers and are never shown to the AI.")

    # New orders requested through the Book Server (our MCP server), waiting for staff to confirm.
    st.markdown("##### New order requests · from the Book Server (MCP)")
    path = store.BASE / "order_requests.csv"
    reqs = store._read(path) if path.exists() else []
    if reqs:
        st.dataframe(pd.DataFrame(reqs), hide_index=True, width="stretch")
    else:
        st.caption("None yet. When a customer asks the help desk to order something, the Book Server adds it here.")

    st.markdown("#### Not yet dispatched: act on the spot")
    waiting = [o for o in store.orders() if store.order_stage(o)["stage"] == "warehouse"]
    if not waiting:
        st.caption("Every order has left the warehouse.")
    for o in waiting:
        with st.container(border=True):
            c1, c2, c3 = st.columns([2.4, 1.6, 1.2], vertical_alignment="center")
            c1.markdown(
                f'<div class="t" style="font-weight:700">Order #{o["order_id"]} · {html.escape(o["customer"])}</div>'
                f'<div style="font-size:.84rem;color:var(--muted)">{html.escape(o["item"])} · size '
                f'{html.escape(o["size"])} · PKR {o["price_pkr"]} · {html.escape(o["city"])}<br>'
                f'{html.escape(o["status"])}</div>', unsafe_allow_html=True)
            sizes = [s for s in store.sizes_in_stock(o["item"]) if s.lower() != o["size"].lower()]
            with c2:
                new = st.selectbox("New size", sizes or ["(none in stock)"], key=f"sz_{o['order_id']}",
                                   label_visibility="collapsed")
                if st.button("Change size now", key=f"cs_{o['order_id']}", icon=":material/swap_horiz:",
                             disabled=not sizes, width="stretch"):
                    act(store.admin_change_size(o["order_id"], new))
            with c3, st.popover("Cancel order", icon=":material/cancel:", width="stretch"):
                st.markdown(f"Cancel order **#{o['order_id']}** and return **PKR {o['price_pkr']}** to "
                            f"{html.escape(o['customer'])}? The packed piece goes back into stock.")
                if st.button("Yes, cancel it", key=f"cx_{o['order_id']}", type="primary"):
                    act(store.admin_cancel_order(o["order_id"]))


def stock_tab() -> None:
    rows = store.stock()
    df = pd.DataFrame([{"Item": r["item"], "Size": r["size"], "Pieces": int(r["pieces"]),
                        "Status": "Out of stock" if int(r["pieces"]) == 0
                        else "Low" if int(r["pieces"]) <= store.LOW_STOCK else "In stock"} for r in rows])
    if df.empty:
        st.info("stock.csv is empty.")
        return
    c1, c2, c3 = st.columns(3)
    c1.metric("Pieces on hand", int(df["Pieces"].sum()))
    c2.metric("Sizes running low", int((df["Status"] == "Low").sum()))
    c3.metric("Sizes out of stock", int((df["Status"] == "Out of stock").sum()))
    st.dataframe(df, hide_index=True, width="stretch", column_config={
        "Pieces": st.column_config.ProgressColumn("Pieces", min_value=0, max_value=int(df["Pieces"].max()),
                                                  format="%d")})


# ---------------------------------------------------------------- page

gate()

if ss.flash:
    ok, msg = ss.flash
    st.toast(msg, icon=":material/check_circle:" if ok else ":material/error:")
    ss.flash = None

ui.hero("Chaand Mart Admin Console",
        f"Today: {store.today():%d %B %Y} · refunds & exchanges allowed within {store.WINDOW_DAYS} days of delivery",
        '<span class="cm-pill cm-pill-ai cm-pill-live">Live</span>')


@st.fragment(run_every="8s")
def live_summary() -> None:
    summary()


live_summary()

t_chat, t_appr, t_orders, t_stock = st.tabs([":material/forum: Conversations", ":material/approval: Approvals",
                                             ":material/inventory_2: Orders", ":material/checkroom: Stock"])
with t_chat:
    conversations()
with t_appr:
    approvals()
with t_orders:
    orders_tab()
with t_stock:
    stock_tab()
