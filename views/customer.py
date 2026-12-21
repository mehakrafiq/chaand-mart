"""Customer help desk: chat with Chaand Assistant (AI) about orders, exchanges and refunds."""

import html
import re
import time

import streamlit as st
from google.genai import types

import helpdesk_agent as agent
import store
import ui

ss = st.session_state
for key, default in {"chat_id": None, "customer_name": "", "messages": [],
                     "gemini_history": [], "pending": None}.items():
    ss.setdefault(key, default)

SUGGESTIONS = [
    "What's in stock?",
    "Where is my order?",
    "I need a different size",
    "I'd like a refund",
]

FOOTNOTE = ("Chaand Assistant is an AI, not a human, and can make mistakes. Refunds and cancellations "
            "are always approved by Chaand Mart staff. Urgent? Email help@chaandmart.com")


def footnote_under_input() -> None:
    """Show the AI footnote as small print directly under the chat box."""
    st.markdown(
        '<style>[data-testid="stBottomBlockContainer"]::after { content: "' + FOOTNOTE + '"; display: block;'
        " text-align: center; font-size: .72rem; color: var(--muted); padding: 6px 8px 0; }</style>",
        unsafe_allow_html=True,
    )


def start_chat(name: str) -> None:
    chat = store.new_chat(name)
    greeting = (
        f"Assalam-o-alaikum **{name}**! I'm **Chaand Assistant**.\n"
        "Ask me what's in stock or which sizes are available, or give me your order number to track "
        "it, change its size, or ask for a refund. How can I help?"
    )
    store.add_message(chat["id"], "assistant", greeting)
    ss.update(chat_id=chat["id"], customer_name=name, gemini_history=[], pending=None,
              messages=[{"role": "assistant", "text": greeting, "time": store.now_str()}])


def submit(text: str) -> None:
    text = text.strip()[:1000]
    if not text:
        return
    ss.messages.append({"role": "customer", "text": text, "time": store.now_str()})
    store.add_message(ss.chat_id, "customer", text)
    ss.pending = text
    st.rerun()


def typewriter(slot, text: str, steps: list[str]) -> None:
    """Reveal the reply a few words at a time so the answer visibly arrives."""
    words = re.split(r"(\s+)", text)
    step = max(2, len(words) // 60)  # keep the whole animation around a second or two
    for i in range(0, len(words), step):
        slot.markdown(ui.bubble("assistant", "".join(words[: i + step]), store.now_str(), cursor=True),
                      unsafe_allow_html=True)
        time.sleep(0.03)
    slot.markdown(ui.bubble("assistant", text, store.now_str(), steps=steps), unsafe_allow_html=True)


def answer(text: str) -> None:
    """Run the AI for the pending message, showing live progress, then log the reply."""
    tools = agent.HelpDeskTools(ss.customer_name, ss.chat_id)
    history = ss.gemini_history + [types.Content(role="user", parts=[types.Part(text=text)])]
    public_steps, admin_steps = [], []
    error_detail = ""

    typing = st.empty()
    typing.markdown(ui.bubble("assistant", "", store.now_str(), typing=True), unsafe_allow_html=True)
    col, _ = st.columns([3, 1])
    with col:
        status = st.status("Chaand Assistant is reading your message…", expanded=True)

    reply_text, new_history = None, None
    try:
        current = ""
        for event in agent.run_turn(history, tools):
            if event["type"] == "step":
                current = event["label"]
                status.update(label=f"{current}…")
                status.markdown(f"🔎 {current}")
            elif event["type"] == "step_done":
                status.markdown(f"&nbsp;&nbsp;&nbsp;✓ {event['label']}")
                status.update(label="Thinking it over…")
                public_steps.append(f"{current}: {event['label']}")
                admin_steps.append(f"{event['name']}({event['args']}) → {event['result']}")
            elif event["type"] == "reply":
                reply_text, new_history = event["text"], event["history"]
    except agent.AgentUnavailable as e:
        error_detail = str(e)
    except Exception as e:  # never show a traceback to a customer
        error_detail = f"unexpected {type(e).__name__}: {e}"

    typing.empty()
    if reply_text is None:
        status.update(label="We couldn't reach our assistant just now", state="error", expanded=False)
        reply_text = agent.FALLBACK_MESSAGE
        st.markdown(ui.bubble("assistant", reply_text, store.now_str(), error=True), unsafe_allow_html=True)
    else:
        done = f"Checked {len(public_steps)} thing{'s' if len(public_steps) != 1 else ''}" \
            if public_steps else "Answered"
        status.update(label=done, state="complete", expanded=False)
        slot = st.empty()
        typewriter(slot, reply_text, public_steps)
        ss.gemini_history = new_history

    ss.messages.append({"role": "assistant", "text": reply_text, "time": store.now_str(),
                        "steps": public_steps, "error": bool(error_detail)})
    store.add_message(ss.chat_id, "assistant", reply_text, steps=admin_steps,
                      error=error_detail[:400], orders_seen=tools.orders_seen)


# ---------------------------------------------------------------- page

ui.hero(
    "Chaand Mart Help Desk",
    "Stock & sizes · order tracking · exchanges · refunds",
    '<span class="cm-pill cm-pill-ai cm-pill-live">Help desk · online</span>',
)

if not ss.chat_id:
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        st.markdown("### How can we help today?")
        st.caption("Ask about stock and sizes, track an order, or sort out an exchange or refund.")
        with st.form("start_chat", border=False):
            name = st.text_input("Your name", placeholder="e.g. Ayesha", max_chars=40,
                                 help="If you're asking about an order, use the name it was placed under.")
            go = st.form_submit_button("Start chat", type="primary", icon=":material/chat:")
        if go:
            if re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,39}", name.strip()):
                start_chat(name.strip())
                st.rerun()
            else:
                st.error("Please enter your name using letters only (2–40 characters).")
    with right:
        st.markdown(
            '<div class="cm-card"><div class="t">Our promise</div><div class="s">'
            "• Exchanges & refunds within <b>14 days of delivery</b><br>"
            "• Orders not yet dispatched can be <b>cancelled or resized right away</b><br>"
            "• Orders on the way can be returned once delivered<br>"
            "• Urgent? Email <a href='mailto:help@chaandmart.com'>help@chaandmart.com</a></div></div>",
            unsafe_allow_html=True,
        )
    st.markdown(f'<div class="cm-footnote">{html.escape(FOOTNOTE)}</div>', unsafe_allow_html=True)
    st.stop()

# --- sidebar: who is this chat with
with st.sidebar:
    st.markdown(
        f'<div class="cm-card"><div class="t">Your chat</div><div class="s">'
        f"Name: <b>{html.escape(ss.customer_name)}</b><br>Reference: <code>{ss.chat_id}</code><br>"
        "Quote this reference if you email us.</div></div>",
        unsafe_allow_html=True,
    )
    if st.button("Start a new chat", icon=":material/add_comment:", width="stretch",
                 disabled=bool(ss.pending)):
        ss.update(chat_id=None, customer_name="", messages=[], gemini_history=[], pending=None)
        st.rerun()

footnote_under_input()

for m in ss.messages:
    st.markdown(ui.bubble(m["role"], m["text"], m["time"], ss.customer_name,
                          steps=m.get("steps"), error=m.get("error", False)), unsafe_allow_html=True)

if not ss.pending and not any(m["role"] == "customer" for m in ss.messages):
    cols = st.columns(len(SUGGESTIONS))
    for col, text in zip(cols, SUGGESTIONS):
        if col.button(text, width="stretch"):
            submit(text)

prompt = st.chat_input("Message Chaand Assistant…", disabled=bool(ss.pending), max_chars=1000)
if prompt and not ss.pending:
    submit(prompt)

if ss.pending:
    answer(ss.pending)
    ss.pending = None
    st.rerun()
